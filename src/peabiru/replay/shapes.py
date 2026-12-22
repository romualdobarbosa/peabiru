"""The trail of each trip along the shape of its route.

There is a reading every 45 s or so, and a straight line between two of them
cuts through the block where the street turns. The readings are on the shape
(ADR 0012), so the shape says which way the bus went: ``follow_shapes`` adds
the vertices between the two readings, by the distance along the route, each
with the time in proportion to it.

Only what shows. Shapes have a vertex every 20 m or so, and with all of them
the site would not fit in its 100 MB. The line between two readings is
simplified (Douglas-Peucker) and only the vertices needed to stay within
``TOLERANCE_M`` of the shape come in. The numbers are in
``docs/evidencias/replay-2026-12-22.md``.

No vertices in two cases, and the readings stay as they are in both:

- A jump, above ``MAX_SPEED_KMH`` along the route, as in the speed of the gold.
  The point after it has ``TRAIL_BREAK``.
- A detour, where the way along the shape is more than ``MAX_DETOUR`` times
  the straight line. Where the shape passes twice by the same street, a bus
  that hardly moved can go from one passage to the other, and it would run the
  whole way between them. The straight line that is left is short.

A step back along the shape takes the vertices too, in the other order.
"""

import dataclasses

import numpy as np
import pandas as pd
import shapely

from peabiru.replay import trips as trips_lib

COLUMNS = ("shape_lons", "shape_lats", "shape_distances_m")
"""The columns of ``route_directions`` with the vertices of each shape."""

MAX_SPEED_KMH = 120.0
"""Above this the bus jumped. ``max_speed_kmh`` of ``dbt/dbt_project.yml``."""

TOLERANCE_M = 15.0
"""How far the trail may be from the shape between two readings, in meters."""

MAX_DETOUR = 5.0
"""How many times longer than the straight line the way may be."""

# Stretches at a time. There are five vertices to look at for each reading, and
# a day has millions of readings: all at once would take tens of GB.
_BLOCK = 50_000

# Good to 0.3% in the whole city, which is all that the limits above need.
_M_PER_LAT = 111_195.0
_M_PER_LON = _M_PER_LAT * np.cos(np.radians(-23.55))


@dataclasses.dataclass(frozen=True)
class Shapes:
    """The shapes of the route directions, one after the other.

    Attributes:
        route_index: The route direction of each vertex, in increasing order.
        lons: Longitude of each vertex, WGS 84.
        lats: Latitude of each vertex, WGS 84.
        distances_m: Distance along the route of each vertex, in meters,
            increasing inside a shape.
    """

    route_index: np.ndarray
    lons: np.ndarray
    lats: np.ndarray
    distances_m: np.ndarray


def read_shapes(routes: pd.DataFrame) -> Shapes:
    """Takes the shapes out of the ``route_directions`` of the gold.

    Args:
        routes: The ``COLUMNS``, in the order of ``routes.json``.

    Returns:
        The shapes, by the position of their route direction.

    Raises:
        ValueError: If the arrays of a shape do not line up, or its distances
            do not increase.
    """
    lengths = [routes[name].str.len().to_numpy() for name in COLUMNS]
    if any(not np.array_equal(lengths[0], other) for other in lengths[1:]):
        raise ValueError("a shape has arrays of different lengths")
    lons, lats, distances_m = (
        np.concatenate(routes[name].to_list()) for name in COLUMNS
    )
    route_index = np.repeat(np.arange(len(routes)), lengths[0])
    is_same_shape = np.diff(route_index) == 0
    if not np.all((np.diff(distances_m) > 0) | ~is_same_shape):
        raise ValueError("a shape has distances that do not increase")
    return Shapes(route_index, lons, lats, distances_m)


def follow_shapes(trips: trips_lib.Trips, shapes: Shapes) -> trips_lib.Trips:
    """Adds the vertices of the shape between the readings of each trip.

    Args:
        trips: The trips, with readings only and none of them empty.
        shapes: The shapes, by the same ``route_index``.

    Returns:
        The same readings, with the vertices between them and ``TRAIL_BREAK``
        on the ones that come after a jump.
    """
    is_first = np.zeros(len(trips.seconds), dtype=bool)
    is_first[trips.offsets[:-1]] = True
    after = np.flatnonzero(~is_first)
    before = after - 1

    way_m = np.abs(trips.distances_m[after] - trips.distances_m[before])
    seconds = trips.seconds[after] - trips.seconds[before]
    x, y = _to_meters(trips.lons, trips.lats)
    straight_m = np.hypot(x[after] - x[before], y[after] - y[before])
    # As in dbt/models/speed/speed_movements.sql, limit included.
    is_jump = way_m * 3.6 > MAX_SPEED_KMH * seconds
    is_detour = way_m > MAX_DETOUR * straight_m

    flags = trips.flags.copy()
    flags[after[is_jump]] |= trips_lib.TRAIL_BREAK

    is_followed = ~is_jump & ~is_detour
    before, after = before[is_followed], after[is_followed]
    blocks = [
        _find_vertices(
            trips, shapes, before[i : i + _BLOCK], after[i : i + _BLOCK]
        )
        # Once more than needed, so there is a block even without stretches.
        for i in range(0, len(before) + 1, _BLOCK)
    ]
    before, after, vertex = map(np.concatenate, zip(*blocks, strict=True))

    start_m = trips.distances_m[before]
    share = (shapes.distances_m[vertex] - start_m) / (
        trips.distances_m[after] - start_m
    )
    start = trips.seconds[before]
    added = {
        "seconds": start + share * (trips.seconds[after] - start),
        "lons": shapes.lons[vertex],
        "lats": shapes.lats[vertex],
        "distances_m": shapes.distances_m[vertex],
    }
    columns = {
        name: np.insert(getattr(trips, name), after, values)
        for name, values in added.items()
    }
    return trips_lib.Trips(
        # A vertex goes before a reading that is never the first of its trip.
        offsets=trips.offsets + np.searchsorted(after, trips.offsets),
        route_index=trips.route_index,
        flags=np.insert(flags, after, 0),
        **columns,
    )


def _find_vertices(
    trips: trips_lib.Trips,
    shapes: Shapes,
    before: np.ndarray,
    after: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Finds the vertices to add to some stretches.

    Args:
        trips: The trips.
        shapes: The shapes.
        before: The reading where each stretch begins.
        after: The reading where it ends.

    Returns:
        For each vertex, in the order of the trail, the reading before it, the
        reading after it and its position in ``shapes``.
    """
    stretch, vertex = _vertices_between(trips, shapes, before, after)
    # Each line to simplify is a reading, the vertices and the other reading.
    used = np.unique(stretch)
    line = np.concatenate([used, stretch, used])
    x, y = _to_meters(
        *(
            np.concatenate(
                [
                    of_trips[before[used]],
                    of_shapes[vertex],
                    of_trips[after[used]],
                ]
            )
            for of_trips, of_shapes in (
                (trips.lons, shapes.lons),
                (trips.lats, shapes.lats),
            )
        )
    )
    order = np.argsort(line, kind="stable")
    is_needed = np.zeros(len(line), dtype=bool)
    is_needed[order] = _find_corners(x[order], y[order], line[order])
    is_needed = is_needed[len(used) : len(used) + len(vertex)]
    stretch = stretch[is_needed]
    return before[stretch], after[stretch], vertex[is_needed]


def _to_meters(
    lons: np.ndarray, lats: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    return lons * _M_PER_LON, lats * _M_PER_LAT


def _vertices_between(
    trips: trips_lib.Trips,
    shapes: Shapes,
    before: np.ndarray,
    after: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Finds the vertices strictly between the two readings of each stretch.

    Returns:
        The stretch of each vertex, in order, and its position in ``shapes``,
        in the order in which the bus passes by them.
    """
    # One scale for all: each shape begins after the end of the one before.
    size = max(shapes.distances_m.max(), trips.distances_m.max()) + 1
    scale = shapes.route_index * size + shapes.distances_m
    trip = np.searchsorted(trips.offsets, before, side="right") - 1
    base = trips.route_index[trip] * size
    from_m, to_m = trips.distances_m[before], trips.distances_m[after]
    first = np.searchsorted(scale, base + np.minimum(from_m, to_m), "right")
    last = np.searchsorted(scale, base + np.maximum(from_m, to_m), "left")
    counts = np.maximum(last - first, 0)

    stretch = np.repeat(np.arange(len(before)), counts)
    begins = np.cumsum(counts) - counts
    place = np.arange(len(stretch)) - begins[stretch]
    is_back = (to_m < from_m)[stretch]
    vertex = np.where(
        is_back, last[stretch] - 1 - place, first[stretch] + place
    )
    return stretch, vertex


def _find_corners(x: np.ndarray, y: np.ndarray, line: np.ndarray) -> np.ndarray:
    """Tells which points each line needs to stay within the tolerance.

    Args:
        x: West to east of each point, in meters.
        y: South to north of each point, in meters.
        line: The line of each point, in increasing order.

    Returns:
        True for the points that stay. The ends of a line always do.
    """
    is_needed = np.zeros(len(line), dtype=bool)
    if not len(line):
        return is_needed
    # The third coordinate only says which point it is: distances ignore it.
    points = np.column_stack([x, y, np.arange(len(line))])
    _, indices = np.unique(line, return_inverse=True)
    lines = shapely.linestrings(points, indices=indices)
    kept = shapely.simplify(lines, TOLERANCE_M, preserve_topology=False)
    numbers = shapely.get_coordinates(kept, include_z=True)[:, 2]
    is_needed[numbers.astype(np.int64)] = True
    return is_needed
