"""Cuts round-trip shapes into an outbound and a return half (ADR 0017).

Some routes have a single direction in the GTFS, with a shape that covers the
whole round trip, while the API reports readings in both directions. Each of
these shapes is cut at a split point. The part before it is direction 0 and
the part after it is direction 1, whatever the ``direction_id`` the GTFS gives
to the round trip.

How the split point is found. A reading fits a half when it is within
``SPLIT_FIT_DISTANCE_M`` of it. Growing the first half from the start of the
shape, a direction 0 reading fits from the moment the half reaches it for the
first time. In the same way, a direction 1 reading fits until the cut goes
past the last place of the shape near it. So each reading gives one distance,
and the fit of any cut comes from counting them, with no grid of candidates.
The cut chosen is the one with the best fit in the worst of the two
directions, then the best sum of both. Cuts this good usually form a stretch,
because nobody was seen right at the turn: the middle of the longest stretch
is taken, and its length is kept as ``slack_m``.

What the fit says. It is measured on the same readings that chose the cut, all
of them. A single number is adjusted to at least 40 readings, so there is
little room to overfit, and a route served by one vehicle has no other vehicle
to be checked on. A high fit means that no reading contradicts the cut, not
that the turn is exactly there. ``slack_m`` is what tells that: with few
readings around the turn it can reach kilometers.

Second chance. A bus parked for hours keeps reporting, and if the API has its
direction wrong, each report counts against a good cut. A route that fits badly
is judged again with each stand counted once: a reading only counts if the bus
moved ``SPLIT_MOVED_M`` since its last one that did. The limits are the same.
A route that passes this way keeps the cut and the fit of the second judgement.
Routes that pass with all the readings are never judged again.

Excluded routes. They are in the split points with the reason, and have no
rows in the route directions nor in the stops. Their readings find no shape to
be projected on, so they go on without distance along route and without trip.
They are still in the GTFS: the ``route_not_in_gtfs`` check must use the
reference layers, not the route directions returned here.
"""

import dataclasses
import math

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
import shapely.ops

from peabiru.silver import settings

NO_SHAPE = "no_shape"
"""The GTFS gives no shape to the route."""

NO_READINGS = "no_readings"
"""The route has no readings at all, as the metro lines in the GTFS."""

TOO_FEW_READINGS = "too_few_readings"
"""A direction has fewer than ``SPLIT_MIN_READINGS`` readings."""

POOR_FIT = "poor_fit"
"""The best cut fits less than ``SPLIT_MIN_FIT`` of a direction."""

# Readings measured against a shape at a time. Only bounds the memory.
_CHUNK_READINGS = 1_000

_STOP_KEYS = ["route_id", "direction_id", "stop_sequence"]


@dataclasses.dataclass(frozen=True)
class SplitResult:
    """Route directions and stops ready for projection.

    Attributes:
        split_points: One row per route with a single GTFS direction, sorted
            by ``route_id``: ``shape_id``, ``readings_0`` and ``readings_1``
            (readings by direction), ``split_m`` (distance from the start of
            the shape), ``slack_m``, ``fit`` (share of readings that fit, in
            the worst direction, with each stand counted once if the route
            needed it), ``excluded_reason`` (null if it was cut) and
            the split point. A route excluded by ``POOR_FIT`` keeps the best
            cut found. For the other reasons there is none.
        route_directions: One row per route direction, sorted by ``route_id``
            and ``direction_id``, with ``shape_id``, ``length_m`` and the
            line. Both halves keep the ``shape_id`` of the round trip, so it
            does not identify a line here.
        stops: The columns of the reference ``stops.parquet``, with
            ``direction_id`` and ``distance_along_m`` relative to the half. A
            stop exactly at the split point is the end of direction 0.
    """

    split_points: gpd.GeoDataFrame
    route_directions: gpd.GeoDataFrame
    stops: gpd.GeoDataFrame


@dataclasses.dataclass(frozen=True)
class _Split:
    """A cut: where, how far it could move, and the share that fits."""

    split_m: float
    slack_m: float
    fit: float


def single_direction_routes(route_directions: pd.DataFrame) -> list[str]:
    """Returns the routes with a single direction in the GTFS, sorted.

    Args:
        route_directions: The reference route directions.

    Returns:
        The ``route_id`` of each one, to read with ``stage.read_routes``.
    """
    directions = route_directions.groupby("route_id").size()
    return sorted(directions.index[directions == 1])


def split_routes(
    readings: pd.DataFrame,
    shapes: gpd.GeoDataFrame,
    route_directions: pd.DataFrame,
    stops: gpd.GeoDataFrame,
) -> SplitResult:
    """Cuts the shapes of the routes with a single GTFS direction.

    Args:
        readings: The staged readings of at least the routes in
            ``single_direction_routes``. Only ``route_id``, ``direction_id``,
            ``vehicle_id``, ``captured_at``, ``x`` and ``y`` are used, and
            other routes are ignored.
        shapes: The reference shapes, in EPSG:31983.
        route_directions: The reference route directions.
        stops: The reference stops.

    Returns:
        The split points, and the route directions and stops of all the routes
        that were not excluded. Routes with two directions are unchanged.
    """
    route_directions = route_directions[
        ["route_id", "direction_id", "shape_id"]
    ].sort_values(["route_id", "direction_id"])
    lines = shapes.set_index("shape_id").geometry
    # Object, so that a missing shape is None.
    geometry = lines.reindex(route_directions["shape_id"]).to_numpy()
    route_directions = route_directions.assign(geometry=geometry)
    is_single = route_directions["route_id"].isin(
        single_direction_routes(route_directions)
    )
    singles = route_directions[is_single]

    split_points = _split_points(readings, singles, shapes.crs)
    cut_at = split_points[split_points["excluded_reason"].isna()].set_index(
        "route_id"
    )["split_m"]
    return SplitResult(
        split_points=split_points,
        route_directions=_split_lines(
            singles, route_directions[~is_single], cut_at, shapes.crs
        ),
        stops=_split_stops(stops, set(singles["route_id"]), cut_at),
    )


def _split_points(
    readings: pd.DataFrame, singles: pd.DataFrame, crs: object
) -> gpd.GeoDataFrame:
    """Finds the split point of each route, or why there is none."""
    by_route = dict(
        tuple(
            readings[readings["route_id"].isin(singles["route_id"])].groupby(
                "route_id"
            )
        )
    )
    rows = []
    for route in singles.itertuples():
        of_route = by_route.get(route.route_id, readings.iloc[:0])
        outbound, inbound = _by_direction(of_route)
        split = None
        if route.geometry is None:
            reason = NO_SHAPE
        elif of_route.empty:
            reason = NO_READINGS
        elif min(len(outbound), len(inbound)) < settings.SPLIT_MIN_READINGS:
            reason = TOO_FEW_READINGS
        else:
            split = _find_split(route.geometry, outbound, inbound)
            if split.fit < settings.SPLIT_MIN_FIT:
                split = _second_chance(route.geometry, of_route) or split
            reason = POOR_FIT if split.fit < settings.SPLIT_MIN_FIT else None
        rows.append(
            {
                "route_id": route.route_id,
                "shape_id": route.shape_id,
                "readings_0": len(outbound),
                "readings_1": len(inbound),
                "split_m": split.split_m if split else None,
                "slack_m": split.slack_m if split else None,
                "fit": split.fit if split else None,
                "excluded_reason": reason,
                "geometry": (
                    route.geometry.interpolate(split.split_m) if split else None
                ),
            }
        )
    columns = {
        "route_id": "str",
        "shape_id": "str",
        "readings_0": "int64",
        "readings_1": "int64",
        "split_m": "float64",
        "slack_m": "float64",
        "fit": "float64",
        "excluded_reason": "str",
    }
    table = pd.DataFrame(rows, columns=[*columns, "geometry"])
    return gpd.GeoDataFrame(table.astype(columns), geometry="geometry", crs=crs)


def _by_direction(readings: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """The positions of direction 0 and of direction 1, of shape ``(n, 2)``."""
    outbound, inbound = (
        readings.loc[
            readings["direction_id"] == direction, ["x", "y"]
        ].to_numpy()
        for direction in (0, 1)
    )
    return outbound, inbound


def _second_chance(
    line: shapely.LineString, readings: pd.DataFrame
) -> _Split | None:
    """Judges a route again with each stand of a bus counted once.

    Args:
        line: The shape of the round trip.
        readings: All the readings of the route.

    Returns:
        The cut, or None if it still fits badly or if a direction is left with
        fewer than ``SPLIT_MIN_READINGS`` readings.
    """
    outbound, inbound = _by_direction(_without_stands(readings))
    if min(len(outbound), len(inbound)) < settings.SPLIT_MIN_READINGS:
        return None
    split = _find_split(line, outbound, inbound)
    return split if split.fit >= settings.SPLIT_MIN_FIT else None


def _without_stands(readings: pd.DataFrame) -> pd.DataFrame:
    """Keeps a reading only if the bus moved since the last one kept.

    The first reading of a vehicle, and the first after a change of direction,
    are always kept.
    """
    readings = readings.sort_values(
        ["vehicle_id", "captured_at", "direction_id", "x", "y"]
    )
    kept = np.zeros(len(readings), dtype=bool)
    last_key, last_x, last_y = None, 0.0, 0.0
    columns = ["vehicle_id", "direction_id", "x", "y"]
    rows = readings[columns].itertuples(index=False, name=None)
    for i, (vehicle_id, direction_id, x, y) in enumerate(rows):
        key = (vehicle_id, direction_id)
        moved_m = math.hypot(x - last_x, y - last_y)
        if key != last_key or moved_m >= settings.SPLIT_MOVED_M:
            kept[i] = True
            last_key, last_x, last_y = key, x, y
    return readings[kept]


def _find_split(
    line: shapely.LineString, outbound: np.ndarray, inbound: np.ndarray
) -> _Split:
    """Finds the cut that best separates the two directions.

    Args:
        line: The shape of the round trip.
        outbound: Positions of direction 0, of shape ``(n, 2)``.
        inbound: Positions of direction 1, of shape ``(m, 2)``.

    Returns:
        The middle of the longest stretch of best cuts.
    """
    # A direction 0 reading fits a cut at or after `first`, and a direction 1
    # reading fits a cut at or before `last`.
    first = np.sort(_reach(line, outbound)[0])
    last = np.sort(_reach(line, inbound)[1])
    low = settings.SPLIT_MIN_SHARE * line.length
    high = settings.SPLIT_MAX_SHARE * line.length
    edges = np.unique(np.clip(np.concatenate([first, last]), low, high))
    edges = np.unique(np.concatenate([[low], edges, [high]]))

    # The fit only changes at an edge, so the edges and one place between each
    # two of them cover every possible cut.
    cuts = np.empty(2 * len(edges) - 1)
    cuts[::2] = edges
    cuts[1::2] = (edges[:-1] + edges[1:]) / 2
    fit_0 = np.searchsorted(first, cuts, side="right") / len(first)
    fit_1 = 1 - np.searchsorted(last, cuts, side="left") / len(last)
    worst = np.minimum(fit_0, fit_1)
    total = np.where(worst == worst.max(), fit_0 + fit_1, -1.0)
    best = np.flatnonzero(total == total.max())

    stretches = np.split(best, np.flatnonzero(np.diff(best) > 1) + 1)
    starts = cuts[[stretch[0] for stretch in stretches]]
    ends = cuts[[stretch[-1] for stretch in stretches]]
    longest = np.argmax(ends - starts)
    start, end = float(starts[longest]), float(ends[longest])
    return _Split(
        split_m=(start + end) / 2,
        slack_m=end - start,
        fit=float(worst.max()),
    )


def _reach(
    line: shapely.LineString, points: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Finds where a line is near each point for the first and the last time.

    Args:
        line: The shape, in a metric CRS.
        points: Positions, of shape ``(n, 2)``.

    Returns:
        Two arrays with the first and the last distance along the line that
        are within ``SPLIT_FIT_DISTANCE_M`` of each point. A point that is
        never that close gets infinity and minus infinity, which fit no cut.
    """
    reach_m = settings.SPLIT_FIT_DISTANCE_M
    coords = shapely.get_coordinates(line)
    delta = np.diff(coords, axis=0)
    length = np.hypot(delta[:, 0], delta[:, 1])
    begins_at = np.cumsum(length) - length
    real = length > 0
    start, length, begins_at = coords[:-1][real], length[real], begins_at[real]
    unit = delta[real] / length[:, None]

    first = np.empty(len(points))
    last = np.empty(len(points))
    for i in range(0, len(points), _CHUNK_READINGS):
        chunk = slice(i, i + _CHUNK_READINGS)
        offset = points[chunk, None, :] - start[None, :, :]
        # Each segment is inside the circle around the point from `enters` to
        # `leaves`, unless that stretch falls outside the segment.
        along = np.einsum("nsk,sk->ns", offset, unit)
        across2 = np.einsum("nsk,nsk->ns", offset, offset) - along**2
        half_chord = np.sqrt(np.maximum(reach_m**2 - across2, 0))
        enters = np.maximum(along - half_chord, 0)
        leaves = np.minimum(along + half_chord, length)
        near = (across2 <= reach_m**2) & (enters <= leaves)
        first[chunk] = np.where(near, begins_at + enters, np.inf).min(axis=1)
        last[chunk] = np.where(near, begins_at + leaves, -np.inf).max(axis=1)
    return first, last


def _split_lines(
    singles: pd.DataFrame,
    others: pd.DataFrame,
    cut_at: pd.Series,
    crs: object,
) -> gpd.GeoDataFrame:
    """Puts together the halves and the routes with two directions."""
    cut = singles[singles["route_id"].isin(cut_at.index)]
    halves = [
        (
            route.route_id,
            direction_id,
            route.shape_id,
            shapely.ops.substring(route.geometry, start, end),
        )
        for route in cut.itertuples()
        for direction_id, start, end in (
            (0, 0.0, cut_at[route.route_id]),
            (1, cut_at[route.route_id], route.geometry.length),
        )
    ]
    columns = ["route_id", "direction_id", "shape_id", "geometry"]
    table = pd.DataFrame(
        [*halves, *others[columns].itertuples(index=False, name=None)],
        columns=columns,
    ).astype({"route_id": "str", "direction_id": "int64", "shape_id": "str"})
    table = gpd.GeoDataFrame(
        table.sort_values(["route_id", "direction_id"], ignore_index=True),
        geometry="geometry",
        crs=crs,
    )
    table.insert(3, "length_m", table.geometry.length.astype("float64"))
    return table


def _split_stops(
    stops: gpd.GeoDataFrame, singles: set[str], cut_at: pd.Series
) -> gpd.GeoDataFrame:
    """Moves each stop of a cut route to its half."""
    excluded = stops["route_id"].isin(singles - set(cut_at.index))
    stops = stops[~excluded].copy()
    split_m = stops["route_id"].map(cut_at).astype("float64")
    # Comparing with the NaN of a route that was not cut gives False.
    in_return = stops["distance_along_m"] > split_m
    stops["direction_id"] = (
        stops["direction_id"].where(split_m.isna(), 0).mask(in_return, 1)
    )
    stops["distance_along_m"] -= split_m.where(in_return, 0.0)
    return stops.sort_values(_STOP_KEYS, ignore_index=True)
