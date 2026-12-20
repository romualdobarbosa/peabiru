"""Finds where along its shape each reading is (ADR 0012).

Most readings are near a single place of their shape. Some are near several:
on a street the route uses twice, on the two lanes of an avenue or in a
terminal. There, the place comes from the other readings of the same stretch,
the readings of a vehicle with nothing in between that starts it over.

Places. Every place where the shape passes within ``settings.OFF_ROUTE_M`` of
the reading is a candidate, not only the nearest. SPTrans reports positions
already on the shape, but often on the wrong lane: a bus on its way back
appears on the lane it came by, going backward, and then leaps ahead.

Window. From the place of the previous reading, a bus can be anywhere from
there to as far ahead as ``settings.JUMP_MIN_SPEED_KMH`` takes it. Each meter
outside this window costs 1, and so a small step back, which is noise, is
cheaper than a leap to another pass. The cost stops growing at
``settings.TRIP_MAX_BACKWARD_M``: past that it is another trip anyway, and the
bus may start over at any place. Two small costs settle what the window leaves
open: the nearest place to the reading, then the nearest one ahead.

The places chosen are the ones with the lowest cost for the whole stretch, not
one reading at a time. That is what settles the first reading, which has
nothing before it, and what keeps a wrong guess from carrying over to the next
readings: no choice is final until a reading with a single place.

Starting over. A stretch ends when the route or the direction changes, when
there are more than ``settings.TRIP_MAX_GAP_S`` without readings, or at a
jump. Two kinds of readings are placed on their own and the next one ignores
them: the ones off route, and the ones in the middle of a jump that returns
(``link_readings``).
"""

import dataclasses

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from peabiru.silver import settings

_ROUTE_KEYS = ["route_id", "direction_id"]
_SORT_KEYS = ["vehicle_id", "captured_at", "reading_id"]

_KMH_PER_MS = 3.6

# Cost of each meter between a reading and a place, beyond the nearest place.
# Places on the two lanes of a street are 10 to 40 m apart, so this is worth
# a step back of a few meters and no more.
_COST_PER_M_AWAY = 1 / 3

# Cost of each meter ahead. Only to prefer the nearest of two places ahead.
_COST_PER_M_AHEAD = 0.001

# Costs this close are a tie, and not a rounding error.
_SAME_COST = 1e-6

# A reading closer than this to the one before is the same position repeated.
# It says nothing new about which place is the nearest, so a bus parked for an
# hour does not count as a hundred readings.
_SAME_POSITION_M = 1.0

# Two places closer than this along the shape are the same one, seen from both
# sides of a vertex.
_SAME_PLACE_M = 1.0


@dataclasses.dataclass(frozen=True)
class _Places:
    """The candidate places of some readings.

    Attributes:
        reading: Which reading each place is for, in increasing order.
        along: Distance along the shape, increasing within a reading.
        away: Distance from the reading to the place.
    """

    reading: np.ndarray
    along: np.ndarray
    away: np.ndarray


def locate_readings(
    readings: pd.DataFrame, route_directions: gpd.GeoDataFrame
) -> pd.DataFrame:
    """Adds how far along its shape each reading is.

    Readings that are going to the quarantine for another reason, as a route
    out of the GTFS, should be left out before: here they would count as a
    change of route.

    Args:
        readings: All the readings of some vehicles, such as a part from
            ``stage.read_part``, in any order.
        route_directions: The ones from ``split.split_routes``.

    Returns:
        A copy of ``readings``, with the same rows, order and index, plus two
        columns, both missing when the reading has no route direction:

        - ``distance_along_m`` (float64): from 0 to the length of the shape.
        - ``distance_from_shape_m`` (float64): to the nearest place of the
          shape, which on a street with two lanes may not be the one in
          ``distance_along_m``.
    """
    places, from_shape = _find_places(readings, route_directions)
    located = readings.assign(
        distance_along_m=np.nan, distance_from_shape_m=from_shape
    )
    located["distance_along_m"] = _choose_places(located, places)
    return located


def is_jump(distance_m: np.ndarray, elapsed_s: np.ndarray) -> np.ndarray:
    """Tells which pairs of readings of a vehicle are an impossible jump.

    Args:
        distance_m: Straight line between the two readings.
        elapsed_s: Time between them, not negative.

    Returns:
        True where the distance is at least ``settings.JUMP_MIN_DISTANCE_M``
        and the speed at least ``settings.JUMP_MIN_SPEED_KMH``.
    """
    return (distance_m >= settings.JUMP_MIN_DISTANCE_M) & (
        distance_m * _KMH_PER_MS >= settings.JUMP_MIN_SPEED_KMH * elapsed_s
    )


def link_readings(readings: pd.DataFrame) -> pd.DataFrame:
    """Finds the reading each one comes after, skipping the bad ones.

    A jump is undone when the reading after it is less than
    ``settings.JUMP_RETURN_M`` from the one before it. The reading in the
    middle is then left out, and the next one comes after the one before the
    jump. Readings off route are left out too, and never make a jump.

    Args:
        readings: What ``locate_readings`` returned.

    Returns:
        One row per reading, with the same order and index:

        - ``previous`` (int64): position, in ``readings``, of the previous
          reading of the same vehicle, whatever its route. It is -1 for the
          first one and for a reading off route.
        - ``is_undone_jump`` (bool): the reading in the middle of a jump that
          returns. Its ``previous`` is the reading before the jump.
    """
    order = _time_order(readings)
    off_route = (
        readings["distance_from_shape_m"].to_numpy() > settings.OFF_ROUTE_M
    )
    kept = order[~off_route[order]]
    vehicle = readings["vehicle_id"].to_numpy()[kept]

    previous = np.full(len(readings), -1)
    undone = np.zeros(len(readings), dtype=bool)
    # Each reading of `kept` against the one before, and against the one two
    # places before.
    follows = np.zeros(len(kept), dtype=bool)
    follows[1:] = vehicle[1:] == vehicle[:-1]
    previous[kept[1:]] = np.where(follows[1:], kept[:-1], -1)
    jumps = follows & is_jump(*_movement(readings, previous[kept], kept))
    returns = np.zeros(len(kept), dtype=bool)
    returns[2:] = (vehicle[2:] == vehicle[:-2]) & (
        _movement(readings, kept[:-2], kept[2:])[0] < settings.JUMP_RETURN_M
    )

    # In time order, because the reading after an undone jump is compared to
    # the one before the jump, and so it cannot be a jump itself.
    last = -1
    for middle in np.flatnonzero(jumps[:-1] & returns[1:]):
        if middle - 1 != last:
            undone[kept[middle]] = True
            previous[kept[middle + 1]] = kept[middle - 1]
            last = middle
    return pd.DataFrame(
        {"previous": previous, "is_undone_jump": undone}, index=readings.index
    )


def _time_order(readings: pd.DataFrame) -> np.ndarray:
    """Positions of the readings sorted by vehicle and capture time."""
    keys = readings[_SORT_KEYS].reset_index(drop=True)
    return keys.sort_values(_SORT_KEYS).index.to_numpy()


def _movement(
    readings: pd.DataFrame, before: np.ndarray, after: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Straight distance and seconds between readings at some positions."""
    x, y = readings["x"].to_numpy(), readings["y"].to_numpy()
    # Without the time zone, or it would be an array of Python objects.
    time = readings["captured_at"].dt.tz_localize(None).to_numpy()
    return (
        np.hypot(x[after] - x[before], y[after] - y[before]),
        (time[after] - time[before]) / np.timedelta64(1, "s"),
    )


def _find_places(
    readings: pd.DataFrame, route_directions: gpd.GeoDataFrame
) -> tuple[_Places, np.ndarray]:
    """Finds the places of every reading, and its distance to the shape."""
    lines = {
        (route.route_id, route.direction_id): route.geometry
        for route in route_directions.itertuples()
        if route.geometry is not None
    }
    xy = readings[["x", "y"]].to_numpy()
    from_shape = np.full(len(readings), np.nan)
    found = [_Places(np.empty(0, dtype=np.int64), np.empty(0), np.empty(0))]
    # The projection to meters gives infinity when it fails.
    has_position = np.isfinite(xy).all(axis=1)
    for key, of_route in readings.groupby(_ROUTE_KEYS).indices.items():
        if key in lines:
            rows = of_route[has_position[of_route]]
            places, from_shape[rows] = _places_on(lines[key], xy[rows])
            found.append(
                dataclasses.replace(places, reading=rows[places.reading])
            )
    places = _Places(
        *(
            np.concatenate([getattr(p, field.name) for p in found])
            for field in dataclasses.fields(_Places)
        )
    )
    order = np.argsort(places.reading, kind="stable")
    return (
        _Places(places.reading[order], places.along[order], places.away[order]),
        from_shape,
    )


def _places_on(
    line: shapely.LineString, xy: np.ndarray
) -> tuple[_Places, np.ndarray]:
    """Finds the places of a line near each position.

    Args:
        line: The shape, in a metric CRS.
        xy: Positions, of shape ``(n, 2)``.

    Returns:
        The places, and the distance from each position to the line. A
        position farther than ``settings.OFF_ROUTE_M`` from the line gets only
        the nearest place.
    """
    points = shapely.points(xy)
    from_line = shapely.distance(line, points)

    coords = shapely.get_coordinates(line)
    real = np.any(np.diff(coords, axis=0) != 0, axis=1)
    coords = np.concatenate([coords[:-1][real], coords[-1:]])
    delta = np.diff(coords, axis=0)
    length = np.hypot(delta[:, 0], delta[:, 1])
    begins_at = np.cumsum(length) - length

    segments = shapely.linestrings(np.stack([coords[:-1], coords[1:]], axis=1))
    point, segment = shapely.STRtree(segments).query(
        points, predicate="dwithin", distance=settings.OFF_ROUTE_M
    )
    order = np.lexsort((segment, point))
    point, segment = point[order], segment[order]

    offset = xy[point] - coords[segment]
    share = np.einsum("nk,nk->n", offset, delta[segment]) / length[segment] ** 2
    share = np.clip(share, 0, 1)
    away = np.linalg.norm(offset - share[:, None] * delta[segment], axis=1)

    # The line is a candidate where it stops getting closer to the point and
    # starts getting farther: inside a segment, or at a vertex that is the
    # nearest end of both its segments. The vertex is counted in the first.
    last = len(segments) - 1
    paired = (point[1:] == point[:-1]) & (np.diff(segment) == 1)
    starts_next = np.append(paired & (share[1:] == 0), False)
    is_place = (
        ((share > 0) & (share < 1))
        | ((share == 1) & (starts_next | (segment == last)))
        | ((share == 0) & (segment == 0))
    )
    along = begins_at[segment] + share * length[segment]
    point, along, away = point[is_place], along[is_place], away[is_place]

    close = (np.diff(point) == 0) & (np.diff(along) < _SAME_PLACE_M)
    closer_first = away[:-1] <= away[1:]
    repeated = np.zeros(len(point), dtype=bool)
    repeated[1:] |= close & closer_first
    repeated[:-1] |= close & ~closer_first
    point, along, away = point[~repeated], along[~repeated], away[~repeated]

    # Off route, or at the very limit, where rounding may go either way.
    alone = np.setdiff1d(np.flatnonzero(np.isfinite(from_line)), point)
    point = np.concatenate([point, alone])
    along = np.concatenate(
        [along, shapely.line_locate_point(line, points[alone])]
    )
    away = np.concatenate([away, from_line[alone]])
    # The sum of the segments may pass the length by a rounding error.
    return _Places(point, np.clip(along, 0, line.length), away), from_line


def _choose_places(readings: pd.DataFrame, places: _Places) -> np.ndarray:
    """Chooses one place for each reading.

    Args:
        readings: The readings, with ``distance_from_shape_m``.
        places: Their candidate places.

    Returns:
        The distance along the shape of each reading, NaN if it has no place.
    """
    count = np.bincount(places.reading, minlength=len(readings))
    first = np.cumsum(count) - count
    previous, reach = _stretches(readings, has_place=count > 0)
    positions = np.arange(len(readings))

    is_new = (previous < 0) | (
        _movement(readings, previous, positions)[0] > _SAME_POSITION_M
    )
    beyond_nearest = (
        places.away
        - readings["distance_from_shape_m"].to_numpy()[places.reading]
    )
    place_cost = np.where(
        is_new[places.reading], _COST_PER_M_AWAY * beyond_nearest, 0.0
    )

    chosen = np.zeros(len(readings), dtype=np.int64)
    # Most readings have a single place. Only the others, and the ones right
    # after them, go through the search. `costs` has, for each place of a
    # reading, the lowest cost of a stretch that ends there, and `came_from`
    # the place of the previous reading in that stretch.
    several = count > 1
    searched = several | ((previous >= 0) & several[previous])
    continued = np.zeros(len(readings), dtype=bool)
    continued[previous[previous >= 0]] = True
    costs: dict[int, list[float]] = {}
    came_from: dict[int, list[int]] = {}
    order = _time_order(readings)
    for reading in order[searched[order]].tolist():
        these = slice(first[reading], first[reading] + count[reading])
        cost = place_cost[these].tolist()
        before = int(previous[reading])
        if before >= 0:
            those = slice(first[before], first[before] + count[before])
            steps, came_from[reading] = _cheapest_steps(
                places.along[those].tolist(),
                costs.pop(before, [0.0]),
                places.along[these].tolist(),
                float(reach[reading]),
            )
            cost = [a + b for a, b in zip(cost, steps, strict=True)]
        if several[reading] and continued[reading]:
            costs[reading] = cost
            continue
        # A single place, or the last reading: what came before is settled.
        chosen[reading] = _cheapest(cost)
        settled = reading
        while settled in came_from:
            origin = came_from.pop(settled)[chosen[settled]]
            settled = int(previous[settled])
            chosen[settled] = origin

    along = np.full(len(readings), np.nan)
    placed = count > 0
    along[placed] = places.along[(first + chosen)[placed]]
    return along


def _cheapest_steps(
    origins: list[float],
    origin_costs: list[float],
    destinations: list[float],
    reach_m: float,
) -> tuple[list[float], list[int]]:
    """Finds the cheapest way to each place of a reading.

    Args:
        origins: Distance along the shape of the places of the previous one.
        origin_costs: Cost of having got to each of them.
        destinations: Distance along the shape of the places to go to.
        reach_m: How far ahead the bus may have gone.

    Returns:
        For each destination, the cost and the position of the origin.
    """
    costs, came_from = [], []
    for destination in destinations:
        options = [
            cost + _step_cost(destination - origin, reach_m)
            for origin, cost in zip(origins, origin_costs, strict=True)
        ]
        best = _cheapest(options)
        costs.append(options[best])
        came_from.append(best)
    return costs, came_from


def _stretches(
    readings: pd.DataFrame, has_place: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Finds the reading each one continues from.

    Args:
        readings: The readings, with ``distance_from_shape_m``.
        has_place: Which of them have any place on a shape.

    Returns:
        The position of the previous reading of the same stretch, or -1 if the
        reading starts one, and how far ahead of it the bus may be.
    """
    links = link_readings(readings)
    previous = links["previous"].to_numpy()
    distance, elapsed = _movement(readings, previous, np.arange(len(readings)))
    route = readings.groupby(_ROUTE_KEYS).ngroup().to_numpy()
    starts = (
        (previous < 0)
        | ~has_place
        | ~has_place[previous]
        | links["is_undone_jump"].to_numpy()
        | (route != route[previous])
        | (elapsed > settings.TRIP_MAX_GAP_S)
        | is_jump(distance, elapsed)
    )
    reach = settings.JUMP_MIN_SPEED_KMH / _KMH_PER_MS * elapsed
    return np.where(starts, -1, previous), reach


def _step_cost(ahead_m: float, reach_m: float) -> float:
    """Cost of moving some meters along the shape, negative if backward."""
    if ahead_m < -settings.TRIP_MAX_BACKWARD_M:
        # Another trip. With everything else equal, it starts from as far
        # along as possible: the bus finishes one lap before the next.
        return settings.TRIP_MAX_BACKWARD_M + 2 * _COST_PER_M_AHEAD * ahead_m
    if ahead_m < 0:
        return -ahead_m
    outside_m = min(max(ahead_m - reach_m, 0), settings.TRIP_MAX_BACKWARD_M)
    return outside_m + _COST_PER_M_AHEAD * ahead_m


def _cheapest(costs: list[float]) -> int:
    """Position of the lowest cost, the first one in a tie."""
    limit = min(costs) + _SAME_COST
    return next(i for i, cost in enumerate(costs) if cost <= limit)
