"""Corrects the direction when the API reports the wrong one (ADR 0018).

The API sometimes reports a vehicle in one direction while it drives the
other, and snaps its position to the shape of the direction it reports. On
that shape the bus seems to move backward. On the shape of the other direction
of the same route it moves forward.

Stretches. The direction is chosen for a stretch at a time: readings of a
vehicle in a row, on one route and reported direction, with no gap longer
than ``settings.TRIP_MAX_GAP_S``, no jump and no reading without distance
along route in between. A change of the reported direction always starts
another stretch, so a switch made by the API is never undone. Readings off
route and in the middle of a jump that returns (``progress.link_readings``)
are in no stretch and keep the reported direction.

Search. Inside a stretch, each reading is on the reported direction or on the
other, and the sequence with the lowest cost wins, as in the 2026-12-19
amendment to ADR 0012. A movement costs the meters it goes back along the
shape of its direction, plus the meters beyond what
``settings.JUMP_MIN_SPEED_KMH`` allows going forward. Going into the other
direction costs ``settings.DIRECTION_FIX_SWITCH_M``, and so does coming back,
even at the ends of the stretch. On the other direction, each reading costs a
little, and much more for each meter it is beyond ``settings.OFF_ROUTE_M``
from that shape.

Evidence. A run of readings the search put on the other direction is only
corrected with an advance of at least ``settings.DIRECTION_FIX_MIN_ADVANCE_M``
along the other shape, from its first reading to its last, at least
``settings.DIRECTION_FIX_MIN_READINGS`` readings and an average speed up to
``settings.DIRECTION_FIX_MAX_SPEED_KMH``. The others keep the reported
direction.

Distance along route. A corrected reading is placed on the right shape from
its position, not mirrored. Every reading of a vehicle with a correction is
located again (``progress.locate_readings``), because its stretches changed.
A corrected reading may be far from the right shape: the API snapped it to a
street the bus was not on. It keeps its distance from the shape, and the
caller sends it to the quarantine as off route.
"""

import dataclasses

import geopandas as gpd
import numpy as np
import pandas as pd

from peabiru.silver import progress
from peabiru.silver import settings

_KMH_PER_MS = 3.6

# Cost of each reading on the other direction. Only to keep the reported one
# when both explain the readings equally.
_COST_PER_READING = 1.0

# Cost of each meter beyond ``settings.OFF_ROUTE_M`` from the other shape.
# The API snaps positions to the reported shape, so a bus on the other
# direction is near its shape, but not always on it where the two use
# different streets.
_COST_PER_M_AWAY = 10.0

# A cost so high that the reading never goes to the other direction.
_NEVER = 1e7


@dataclasses.dataclass(frozen=True)
class DirectionResult:
    """Readings with the direction corrected.

    Attributes:
        readings: The readings received, with the same rows, order and index.
            ``direction_id`` is the corrected direction and
            ``reported_direction_id`` the one the API reported.
            ``distance_along_m`` and ``distance_from_shape_m`` are measured on
            the shape of the corrected direction.
        stretches: How many runs of readings were corrected.
    """

    readings: pd.DataFrame
    stretches: int


def correct_directions(
    readings: pd.DataFrame, route_directions: gpd.GeoDataFrame
) -> DirectionResult:
    """Moves to the other direction the stretches that drive it.

    Args:
        readings: What ``progress.locate_readings`` returned for all the
            readings of some vehicles, in any order, with ``direction_id`` as
            the API reported it.
        route_directions: The ones from ``split.split_routes``.

    Returns:
        The readings with the corrected direction, and how many runs of
        readings were corrected.
    """
    reported = readings["direction_id"].to_numpy()
    result = readings.assign(reported_direction_id=reported)
    rows, stretch = _stretches(readings)
    candidate = _candidates(readings, route_directions, rows, stretch)
    if not candidate.any():
        return DirectionResult(result, 0)

    # Only the vehicles with a candidate are located on the other direction:
    # the place of a reading depends only on the readings of its vehicle.
    vehicle = readings["vehicle_id"].to_numpy()
    of_vehicles = np.isin(vehicle, np.unique(vehicle[rows[candidate]]))
    other = readings[of_vehicles].assign(direction_id=1 - reported[of_vehicles])
    other = progress.locate_readings(other, route_directions)
    other_along = np.full(len(readings), np.nan)
    other_away = np.full(len(readings), np.nan)
    other_along[of_vehicles] = other["distance_along_m"].to_numpy()
    other_away[of_vehicles] = other["distance_from_shape_m"].to_numpy()

    rows, stretch = rows[candidate], stretch[candidate]
    seconds = _seconds(readings)[rows]
    on_other = _search(
        stretch,
        seconds,
        readings["distance_along_m"].to_numpy()[rows],
        other_along[rows],
        other_away[rows],
    )
    corrected, count = _with_evidence(
        stretch, on_other, other_along[rows], seconds
    )
    if not count:
        return DirectionResult(result, 0)

    flipped = rows[corrected]
    direction = reported.copy()
    direction[flipped] = 1 - reported[flipped]
    result["direction_id"] = direction
    again = np.isin(vehicle, np.unique(vehicle[flipped]))
    located = progress.locate_readings(result[again], route_directions)
    for column in ("distance_along_m", "distance_from_shape_m"):
        values = result[column].to_numpy(copy=True)
        values[again] = located[column].to_numpy()
        result[column] = values
    return DirectionResult(result, count)


def _seconds(readings: pd.DataFrame) -> np.ndarray:
    """Capture time of each reading, in seconds."""
    time = readings["captured_at"].dt.tz_localize(None).to_numpy()
    return (time - np.datetime64(0, "s")) / np.timedelta64(1, "s")


def _stretches(readings: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Finds the stretches.

    Returns:
        The positions of the readings in a stretch, sorted by vehicle and
        time, and the number of the stretch of each, increasing.
    """
    links = progress.link_readings(readings)
    previous = links["previous"].to_numpy()
    along = readings["distance_along_m"].to_numpy()
    usable = (
        ~np.isnan(along)
        & ~(readings["distance_from_shape_m"].to_numpy() > settings.OFF_ROUTE_M)
        & ~links["is_undone_jump"].to_numpy()
    )
    order = progress._time_order(readings)
    rows = order[usable[order]]
    before = previous[rows]
    distance_m, elapsed_s = progress._movement(readings, before, rows)
    route = readings.groupby(["route_id", "direction_id"]).ngroup().to_numpy()
    starts = (
        (before < 0)
        | (before != np.r_[-1, rows[:-1]])
        | (route[rows] != route[before])
        | (elapsed_s > settings.TRIP_MAX_GAP_S)
        | (elapsed_s <= 0)
        | progress.is_jump(distance_m, elapsed_s)
    )
    return rows, np.cumsum(starts) - 1


def _movement_costs(
    stretch: np.ndarray, seconds: np.ndarray, along: np.ndarray
) -> np.ndarray:
    """Cost of the movement into each reading, zero for the first one."""
    elapsed_s = np.maximum(np.diff(seconds, prepend=seconds[:1]), 1)
    ahead_m = np.diff(along, prepend=along[:1])
    reach_m = settings.JUMP_MIN_SPEED_KMH / _KMH_PER_MS * elapsed_s
    cost = np.maximum(0, -ahead_m) + np.maximum(0, ahead_m - reach_m)
    cost[np.diff(stretch, prepend=-1) != 0] = 0
    return cost


def _candidates(
    readings: pd.DataFrame,
    route_directions: gpd.GeoDataFrame,
    rows: np.ndarray,
    stretch: np.ndarray,
) -> np.ndarray:
    """Tells which readings are in a stretch that the search may change.

    Going to the other direction and back costs twice
    ``settings.DIRECTION_FIX_SWITCH_M``. A stretch whose movements cost less
    than that on the reported direction stays on it, and one of a route
    without the other direction has nowhere to go.
    """
    cost = _movement_costs(
        stretch,
        _seconds(readings)[rows],
        readings["distance_along_m"].to_numpy()[rows],
    )
    total = np.bincount(stretch, weights=cost)[stretch]
    of = readings.iloc[rows]
    has_other = pd.MultiIndex.from_arrays(
        [of["route_id"], 1 - of["direction_id"]]
    ).isin(
        pd.MultiIndex.from_frame(route_directions[["route_id", "direction_id"]])
    )
    return (total >= 2 * settings.DIRECTION_FIX_SWITCH_M) & has_other


def _search(
    stretch: np.ndarray,
    seconds: np.ndarray,
    along: np.ndarray,
    other_along: np.ndarray,
    other_away: np.ndarray,
) -> np.ndarray:
    """Chooses the direction of each reading, by the lowest cost.

    Args:
        stretch: Number of the stretch of each reading, sorted.
        seconds: Capture time.
        along: Distance along the shape of the reported direction.
        other_along: Distance along the shape of the other direction.
        other_away: Distance from the shape of the other direction.

    Returns:
        True for the readings on the other direction.
    """
    switch = float(settings.DIRECTION_FIX_SWITCH_M)
    stay = _movement_costs(stretch, seconds, along).tolist()
    move = _movement_costs(stretch, seconds, other_along).tolist()
    beyond_m = np.maximum(
        0, np.nan_to_num(other_away, nan=np.inf) - settings.OFF_ROUTE_M
    )
    away = np.minimum(
        _COST_PER_READING + _COST_PER_M_AWAY * beyond_m, _NEVER
    ).tolist()

    on_other = np.zeros(len(stretch), dtype=bool)
    starts = np.flatnonzero(np.diff(stretch, prepend=-1) != 0)
    for first, end in zip(
        starts.tolist(), [*starts[1:].tolist(), len(stretch)], strict=True
    ):
        if end - first < 2:  # noqa: PLR2004
            continue
        # Lowest cost of the stretch so far, ending on the reported direction
        # and on the other, and where each reading came from.
        reported_cost = 0.0
        other_cost = switch + away[first] - _COST_PER_READING
        came_from = [(False, False)]
        for row in range(first + 1, end):
            from_reported = reported_cost + stay[row]
            from_other = other_cost + switch + stay[row]
            to_other = reported_cost + switch + move[row]
            kept_other = other_cost + move[row]
            came_from.append(
                (from_other < from_reported, kept_other <= to_other)
            )
            reported_cost = min(from_reported, from_other)
            other_cost = min(kept_other, to_other) + away[row]
        state = other_cost + switch < reported_cost
        for row in range(end - 1, first - 1, -1):
            on_other[row] = state
            state = came_from[row - first][state]
    return on_other


def _with_evidence(
    stretch: np.ndarray,
    on_other: np.ndarray,
    other_along: np.ndarray,
    seconds: np.ndarray,
) -> tuple[np.ndarray, int]:
    """Keeps on the other direction only the runs with enough evidence.

    Returns:
        True for the readings to correct, and how many runs there are.
    """
    run = np.cumsum(
        (np.diff(on_other.astype(np.int8), prepend=0) != 0)
        | (np.diff(stretch, prepend=-1) != 0)
    )
    runs = pd.DataFrame({"run": run, "along": other_along, "seconds": seconds})[
        on_other
    ].groupby("run")
    advance_m = runs["along"].last() - runs["along"].first()
    elapsed_s = (runs["seconds"].last() - runs["seconds"].first()).clip(lower=1)
    good = advance_m.index[
        (advance_m >= settings.DIRECTION_FIX_MIN_ADVANCE_M)
        & (runs.size() >= settings.DIRECTION_FIX_MIN_READINGS)
        & (
            advance_m / elapsed_s * _KMH_PER_MS
            <= settings.DIRECTION_FIX_MAX_SPEED_KMH
        )
    ]
    return on_other & np.isin(run, good), len(good)
