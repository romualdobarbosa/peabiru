"""Splits the readings of each vehicle into trips and lists its jumps.

A trip is a run of readings of a vehicle on one route direction. Each reading
is compared to the one it comes after (``progress.link_readings``), and starts
a trip for the first of these reasons that applies:

1. ``FIRST_READING``: there is nothing before it.
2. ``ROUTE_CHANGE``: the route or the direction is another.
3. ``GAP``: more than ``settings.TRIP_MAX_GAP_S`` after it.
4. ``JUMP``: an impossible jump that stays. One that returns in the next
   reading starts nothing: only the reading in the middle is left out.
5. ``SAME_TIME``: captured at the same time, because time always grows within
   a trip. The collector keeps one reading per vehicle and time, so this is
   not expected.
6. ``BACKWARD``: more than ``settings.TRIP_MAX_BACKWARD_M`` behind the
   farthest point of the trip so far.

Moving back is counted from the farthest point, and not from the reading
before, because a bus reported against its direction moves back a few hundred
meters at a time. Reading by reading it would never pass the limit, and the
trip would run the whole shape in reverse.

Readings without trip. A reading off route or in the middle of a jump that
returns has no trip and does not disturb the trip around it. A reading of a
route that the split left out has no trip either, for lack of a distance along
route, but the bus did leave the other route: the trip before it ends, and the
next reading on a route with a shape starts another.
"""

import dataclasses

import numpy as np
import pandas as pd

from peabiru.silver import progress
from peabiru.silver import settings

FIRST_READING = "first_reading"
"""The first reading of the vehicle."""

ROUTE_CHANGE = "route_change"
"""The vehicle changed route or direction."""

GAP = "gap"
"""Too long without readings."""

JUMP = "jump"
"""An impossible jump that did not return."""

SAME_TIME = "same_time"
"""Captured at the same time as the reading before."""

BACKWARD = "backward"
"""Too far behind the farthest point of the trip."""

START_REASONS = (FIRST_READING, ROUTE_CHANGE, GAP, JUMP, SAME_TIME, BACKWARD)
"""Every value of ``start_reason``, in the order they are checked."""

QUARANTINE = "quarantine"
"""The jump returned: the reading after it goes to the quarantine."""

NEW_TRIP = "new_trip"
"""The jump stayed: the reading after it starts a trip."""

NO_TRIP = "no_trip"
"""The jump stayed, on a route that has no trips (ADR 0017)."""

_KMH_PER_MS = 3.6


@dataclasses.dataclass(frozen=True)
class TripsResult:
    """Readings with their trips, and the two tables that come from them.

    Attributes:
        readings: The readings received, with the same rows, order and index,
            plus ``trip_id`` (str, missing if it has no trip) and
            ``is_undone_jump`` (bool, the ones to quarantine as
            ``impossible_jump``).
        trips: One row per trip, sorted by vehicle and start: ``trip_id``,
            ``vehicle_id``, ``route_id``, ``direction_id``, ``started_at``,
            ``ended_at``, ``from_m`` and ``to_m`` (lowest and highest distance
            along route), ``reading_count``, ``is_complete`` (whether it
            covers the whole shape), ``start_reason`` and
            ``is_direction_corrected`` (whether any reading of it was moved
            to the other direction, ``direction.correct_directions``).
        jumps: One row per jump, sorted by vehicle and time: ``vehicle_id``,
            ``before_reading_id``, ``after_reading_id``,
            ``before_captured_at``, ``after_captured_at``, ``distance_m``
            (straight line), ``speed_kmh`` (apparent, infinite if both have
            the same time) and ``action``.
    """

    readings: pd.DataFrame
    trips: pd.DataFrame
    jumps: pd.DataFrame


def build_trips(
    readings: pd.DataFrame, route_directions: pd.DataFrame, run_id: str
) -> TripsResult:
    """Finds the trips and the jumps of some vehicles.

    Args:
        readings: What ``progress.locate_readings`` returned for all the
            readings of some vehicles, in any order, without the ones out of
            the GTFS or outside the city. If it has
            ``reported_direction_id``, from ``direction.correct_directions``,
            a reading whose ``direction_id`` is another was corrected.
        route_directions: The ones from ``split.split_routes``. Only
            ``route_id``, ``direction_id`` and ``length_m`` are used.
        run_id: The collection run. A ``trip_id`` is the run and the first
            reading of the trip, so it does not depend on the other vehicles.

    Returns:
        The readings with their trips, the trips and the jumps.
    """
    links = progress.link_readings(readings)
    undone = links["is_undone_jump"].to_numpy()
    previous = links["previous"].to_numpy()
    distance_m, elapsed_s = progress._movement(
        readings, previous, np.arange(len(readings))
    )
    jumped = (previous >= 0) & progress.is_jump(distance_m, elapsed_s)

    along = readings["distance_along_m"].to_numpy()
    off_route = (
        readings["distance_from_shape_m"].to_numpy() > settings.OFF_ROUTE_M
    )
    in_trip = ~np.isnan(along) & ~off_route & ~undone
    order = progress._time_order(readings)
    reported = readings.get("reported_direction_id", readings["direction_id"])
    corrected = readings["direction_id"].to_numpy() != reported.to_numpy()

    route = readings.groupby(["route_id", "direction_id"]).ngroup().to_numpy()
    reason = np.select(
        [
            previous < 0,
            (route != route[previous]) | np.isnan(along[previous]),
            elapsed_s > settings.TRIP_MAX_GAP_S,
            jumped,
            elapsed_s <= 0,
        ],
        [FIRST_READING, ROUTE_CHANGE, GAP, JUMP, SAME_TIME],
        default="",
    ).astype(object)

    # From here on, only the readings with a trip, in time order: each trip
    # is a run of rows that begins where there is a reason.
    rows = order[in_trip[order]]
    reason = reason[rows]
    reason[_moves_back(along[rows], reason != "")] = BACKWARD
    starts = reason != ""
    of_trips = readings.iloc[rows]
    first_ids = of_trips["reading_id"].to_numpy(dtype=object)[starts]
    trip_ids = np.array([f"{run_id}:{i}" for i in first_ids], dtype=object)
    number = np.cumsum(starts) - 1

    jump_rows = order[jumped[order]]
    trip_of_reading = np.full(len(readings), None, dtype=object)
    trip_of_reading[rows] = trip_ids[number]
    return TripsResult(
        readings=readings.assign(
            trip_id=pd.array(trip_of_reading, dtype="str"),
            is_undone_jump=undone,
        ),
        trips=_summarize(
            of_trips.assign(is_direction_corrected=corrected[rows]),
            number,
            trip_ids,
            reason[starts],
            route_directions,
        ),
        jumps=_list_jumps(
            readings,
            previous[jump_rows],
            jump_rows,
            np.select([undone, in_trip], [QUARANTINE, NEW_TRIP], NO_TRIP)[
                jump_rows
            ],
        ),
    )


def _moves_back(along: np.ndarray, starts: np.ndarray) -> np.ndarray:
    """Finds where a trip has to start because the bus moved back too far.

    Args:
        along: Distance along route of readings sorted by vehicle and time.
        starts: Which of them start a trip for another reason.

    Returns:
        True for the other readings that start a trip.
    """
    limit = settings.TRIP_MAX_BACKWARD_M
    stretch = np.cumsum(starts)
    farthest = pd.Series(along).groupby(stretch).cummax().to_numpy()
    # A start changes the farthest point of what follows, so the stretches
    # that need one, which are few, are walked reading by reading.
    to_walk = np.isin(stretch, stretch[along < farthest - limit])
    moves_back = np.zeros(len(along), dtype=bool)
    top = 0.0
    for row in np.flatnonzero(to_walk).tolist():
        moves_back[row] = not starts[row] and along[row] < top - limit
        if starts[row] or moves_back[row]:
            top = along[row]
        else:
            top = max(top, along[row])
    return moves_back


def _summarize(
    readings: pd.DataFrame,
    number: np.ndarray,
    trip_ids: np.ndarray,
    reasons: np.ndarray,
    route_directions: pd.DataFrame,
) -> pd.DataFrame:
    """Builds the table of trips.

    Args:
        readings: The readings with a trip, sorted by vehicle and time, with
            ``is_direction_corrected``.
        number: Position of the trip of each one, from 0.
        trip_ids: Id of each trip.
        reasons: Why each trip started.
        route_directions: The route directions, with ``length_m``.
    """
    summary = (
        readings.groupby(number)
        .agg(
            vehicle_id=("vehicle_id", "first"),
            route_id=("route_id", "first"),
            direction_id=("direction_id", "first"),
            started_at=("captured_at", "first"),
            ended_at=("captured_at", "last"),
            from_m=("distance_along_m", "min"),
            to_m=("distance_along_m", "max"),
            reading_count=("reading_id", "size"),
            is_direction_corrected=("is_direction_corrected", "any"),
        )
        .reset_index(drop=True)
    )
    lengths = route_directions.set_index(["route_id", "direction_id"])[
        "length_m"
    ]
    length_m = lengths.reindex(
        pd.MultiIndex.from_frame(summary[["route_id", "direction_id"]])
    ).to_numpy()
    tolerance_m = np.minimum(
        settings.TRIP_END_TOLERANCE_M,
        settings.TRIP_END_TOLERANCE_SHARE * length_m,
    )
    summary.insert(0, "trip_id", pd.array(trip_ids, dtype="str"))
    corrected = summary.pop("is_direction_corrected").astype(bool)
    return summary.assign(
        is_complete=(summary["from_m"] <= tolerance_m)
        & (summary["to_m"] >= length_m - tolerance_m),
        start_reason=pd.array(reasons, dtype="str"),
        is_direction_corrected=corrected,
    )


def _list_jumps(
    readings: pd.DataFrame,
    before: np.ndarray,
    after: np.ndarray,
    actions: np.ndarray,
) -> pd.DataFrame:
    """Builds the table of jumps.

    Args:
        readings: All the readings.
        before: Position of the reading before each jump.
        after: Position of the reading after each jump.
        actions: What was done about each jump.
    """
    left = readings.iloc[before].reset_index(drop=True)
    landed = readings.iloc[after].reset_index(drop=True)
    distance_m, elapsed_s = progress._movement(readings, before, after)
    with np.errstate(divide="ignore"):
        speed_kmh = distance_m / elapsed_s * _KMH_PER_MS
    return pd.DataFrame(
        {
            "vehicle_id": landed["vehicle_id"],
            "before_reading_id": left["reading_id"],
            "after_reading_id": landed["reading_id"],
            "before_captured_at": left["captured_at"],
            "after_captured_at": landed["captured_at"],
            "distance_m": distance_m,
            "speed_kmh": speed_kmh,
            "action": pd.array(actions, dtype="str"),
        }
    )
