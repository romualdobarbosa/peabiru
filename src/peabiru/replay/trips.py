"""The points of each trip, before they become the binary file.

``peabiru export-replay`` goes through these steps, in this order:

1. ``read_trips`` reads ``replay_trips`` of the gold.
2. ``peabiru.replay.shapes.follow_shapes`` adds the vertices of the shape
   between two readings, and marks the jumps.
3. ``cut_window`` drops the points outside the window of the run, and puts one
   at each edge that a trip crosses. It comes after the shapes so that this
   point is on the street, and not on a straight line between two readings.
4. ``mark_terminals`` marks the points at the ends of the line, the added ones
   too.
5. ``cut_part`` takes the trips of one hour, once per part of the hour.
6. ``peabiru.replay.binary.encode`` writes them.

Hours. A file covers an hour of the day in São Paulo. A run from 17:05 to 17:05
has hour 17 on two dates, so that hour has two parts, both in the same file:
when the replay wraps around, the site is already in the right file. A trip of
both parts is there twice, as two trips.
"""

import collections
import dataclasses
import datetime as dt
import math
import pathlib

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from peabiru.collector import explode

TERMINAL_CUT_M = 500.0
"""How close to an end of the shape a point is at a terminal, in meters.

It is ``terminal_cut_m`` of ``dbt/dbt_project.yml``, and so is the next one.
"""

TERMINAL_CUT_SHARE = 0.10
"""The same as a share of the shape. The smaller of the two counts."""

AT_TERMINAL = 1
"""Bit 0 of the flags: the point is at an end of the line."""

TRAIL_BREAK = 2
"""Bit 1 of the flags: no trail from the point before to this one."""

SLACK_BEFORE_SECS = 180
"""How much of a trip comes before the hour, in seconds.

The color of a bus is its speed over the last 3 minutes.
"""

_ROUTE_KEY = ["route_id", "direction_id"]
_ARRAYS = ("instants", "lons", "lats", "distances_m")
_MICROS = 1_000_000


@dataclasses.dataclass(frozen=True)
class Trips:
    """Trips with their points one after the other.

    Attributes:
        offsets: Where each trip begins in the arrays of points, and the total
            at the end, so there is one more than trips.
        route_index: The route direction of each trip, as its position in
            ``routes.json``.
        seconds: When each point is, in seconds since the time origin, in
            increasing order inside a trip. Only the added points have a
            fraction.
        lons: Longitude of each point, WGS 84.
        lats: Latitude of each point, WGS 84.
        distances_m: Distance along the route of each point, in meters.
        flags: ``AT_TERMINAL`` and ``TRAIL_BREAK`` of each point, as uint8.
    """

    offsets: np.ndarray
    route_index: np.ndarray
    seconds: np.ndarray
    lons: np.ndarray
    lats: np.ndarray
    distances_m: np.ndarray
    flags: np.ndarray


def read_trips(
    path: pathlib.Path, routes: pd.DataFrame, origin: dt.datetime
) -> Trips:
    """Reads the ``replay_trips`` of the gold.

    Args:
        path: The Parquet file.
        routes: ``route_id`` and ``direction_id``, in the order of
            ``routes.json``.
        origin: The moment that is second zero, with time zone.

    Returns:
        Every trip, in the order of the file, without flags.

    Raises:
        ValueError: If a column is missing, the arrays of a trip do not line
            up or are not in time order, or a route is not in ``routes``.
        OSError: If the file cannot be read.
    """
    table = read_columns(path, [*_ROUTE_KEY, *_ARRAYS])
    lengths = [pc.list_value_length(table[name]).to_numpy() for name in _ARRAYS]
    if any(not np.array_equal(lengths[0], other) for other in lengths[1:]):
        raise ValueError(f"{path.name} has arrays of different lengths")
    offsets = np.concatenate([[0], np.cumsum(lengths[0], dtype=np.int64)])

    instants = pc.list_flatten(table["instants"])
    micros = instants.cast(pa.timestamp("us", tz="UTC")).cast(pa.int64())
    seconds = (micros.to_numpy() - _to_micros(origin)) / _MICROS
    is_first = np.zeros(len(seconds), dtype=bool)
    is_first[offsets[:-1][lengths[0] > 0]] = True
    if not np.all((np.diff(seconds) > 0) | is_first[1:]):
        raise ValueError(f"{path.name} has a trip that goes back in time")

    index = pd.MultiIndex.from_frame(routes[_ROUTE_KEY])
    keys = table.select(_ROUTE_KEY).to_pandas()
    route_index = index.get_indexer(pd.MultiIndex.from_frame(keys))
    if (route_index < 0).any():
        lost = keys[route_index < 0].iloc[0]
        raise ValueError(
            f"{path.name} has trips of {lost['route_id']}, direction "
            f"{lost['direction_id']}, which is not in route_directions"
        )
    lons, lats, distances_m = (
        pc.list_flatten(table[name]).to_numpy() for name in _ARRAYS[1:]
    )
    return Trips(
        offsets=offsets,
        route_index=route_index,
        seconds=seconds,
        lons=lons,
        lats=lats,
        distances_m=distances_m,
        flags=np.zeros(len(seconds), dtype=np.uint8),
    )


def read_columns(path: pathlib.Path, columns: list[str]) -> pa.Table:
    """Reads some columns of a table of the gold, which must have them all."""
    missing = set(columns) - set(pq.read_schema(path).names)
    if missing:
        raise ValueError(
            f"{path.name} has no {', '.join(sorted(missing))}; run "
            "`peabiru export-gold` again"
        )
    return pq.read_table(path, columns=columns)


def cut_window(trips: Trips, begin: float, end: float) -> Trips:
    """Drops the points outside the window, and the trips left without any.

    A trip that crosses an edge of the window gets a point exactly there, on
    the line between the points around it. The gold has only the first and the
    last reading of a stand, so without it a bus that already stood at the
    start would show up only when it left. If the bus jumped across the edge,
    the point is where it waited, before the jump.

    Args:
        trips: The trips, with ``TRAIL_BREAK`` already set.
        begin: The first second of the window. A point exactly there stays.
        end: Where it ends. A point exactly there goes, unless it is the one
            that closes a trip that goes on.

    Returns:
        The trips with what is left of them.
    """
    first, last = _span(trips, begin, end)
    counts = np.diff(trips.offsets)
    next_seconds = trips.seconds[
        np.minimum(trips.offsets[:-1] + first, len(trips.seconds) - 1)
    ]
    # With a point exactly at the start, there is nothing to add.
    is_on_at_begin = (first > 0) & (first < counts) & (next_seconds > begin)
    is_on_at_end = (last > 0) & (last < counts)
    after = np.concatenate(
        [
            (trips.offsets[:-1] + first)[is_on_at_begin],
            (trips.offsets[:-1] + last)[is_on_at_end],
        ]
    )
    moments = np.repeat(
        [float(begin), float(end)],
        [np.count_nonzero(is_on_at_begin), np.count_nonzero(is_on_at_end)],
    )
    added = is_on_at_begin.astype(np.int64) + is_on_at_end
    return _take(
        _insert_between(trips, after, moments, added),
        first,
        last + added,
        last + added > first,
    )


def mark_terminals(trips: Trips, lengths_m: np.ndarray) -> Trips:
    """Marks the points at the ends of the line, as the gold sees them.

    The speed of the gold (``dbt/models/speed/speed_movements.sql``) keeps the
    movements from ``cut_m`` to ``length_m - cut_m``, both included. Outside of
    that is a terminal.

    Args:
        trips: The trips.
        lengths_m: The length of each route direction, by its index.

    Returns:
        The trips with ``AT_TERMINAL`` set, and the other bits as they were.
    """
    cuts = np.minimum(TERMINAL_CUT_M, TERMINAL_CUT_SHARE * lengths_m)
    counts = np.diff(trips.offsets)
    cut_m = np.repeat(cuts[trips.route_index], counts)
    far_m = np.repeat((lengths_m - cuts)[trips.route_index], counts)
    at_terminal = (trips.distances_m < cut_m) | (trips.distances_m > far_m)
    flags = trips.flags | (at_terminal * np.uint8(AT_TERMINAL))
    return dataclasses.replace(trips, flags=flags)


def cut_part(trips: Trips, begin: float, end: float) -> Trips:
    """Takes the trips that run in a part of an hour.

    Each one comes with some slack, as far as it has it. Before the part, the
    points of the last ``SLACK_BEFORE_SECS`` and the one before them, so its
    speed over that time is right from the turn on. After the part, one point,
    so the bus moves up to the turn. A trip that has no point in the part, but
    has one before and one after, is on its way between the two, and comes
    too.

    Args:
        trips: The trips, already cut to the window.
        begin: The first second of the part, which is in it.
        end: Where the part ends. A point exactly there is of the next one.

    Returns:
        The trips, in the same order.
    """
    first, last = _span(trips, begin, end)
    slack, _ = _span(trips, begin - SLACK_BEFORE_SECS, end)
    counts = np.diff(trips.offsets)
    is_there = (last > first) | ((first > 0) & (last < counts))
    return _take(
        trips,
        np.maximum(slack - 1, 0),
        np.minimum(last + 1, counts),
        is_there,
    )


def join(parts: list[Trips]) -> Trips:
    """Puts the trips of each part one after the other."""
    counts = np.concatenate([np.diff(part.offsets) for part in parts])
    columns = {
        field.name: np.concatenate([getattr(p, field.name) for p in parts])
        for field in dataclasses.fields(Trips)
        if field.name != "offsets"
    }
    return Trips(offsets=np.concatenate([[0], np.cumsum(counts)]), **columns)


def hour_parts(
    origin: dt.datetime, end: float
) -> dict[int, list[tuple[int, int]]]:
    """Splits the run by hour of the day in São Paulo.

    Args:
        origin: Second zero, in a whole second, with time zone.
        end: The second where the run ends.

    Returns:
        For each hour that the run touches, from 0 to 23, where its parts begin
        and end, in seconds since the origin. The last one ends in the next
        whole second.
    """
    local = origin.astimezone(explode.SAO_PAULO)
    turn = local.replace(minute=0, second=0, microsecond=0)
    parts = collections.defaultdict(list)
    begin, last = 0, math.ceil(end)
    while begin < last:
        hour = turn.hour
        turn += dt.timedelta(hours=1)
        stop = min(int((turn - local).total_seconds()), last)
        parts[hour].append((begin, stop))
        begin = stop
    return dict(sorted(parts.items()))


def seconds_since(origin: dt.datetime, moment: dt.datetime) -> float:
    """Returns the seconds between the two, as in ``Trips.seconds``."""
    return (_to_micros(moment) - _to_micros(origin)) / _MICROS


def _to_micros(moment: dt.datetime) -> int:
    epoch = dt.datetime(1970, 1, 1, tzinfo=dt.UTC)
    return (moment - epoch) // dt.timedelta(microseconds=1)


def _span(
    trips: Trips, begin: float, end: float
) -> tuple[np.ndarray, np.ndarray]:
    """Returns how many points each trip has before ``begin`` and ``end``.

    The points are in time order, so these are also the positions, inside the
    trip, of the first point from ``begin`` on and of the first from ``end``.
    """

    def count_before(moment: float) -> np.ndarray:
        total = np.concatenate([[0], np.cumsum(trips.seconds < moment)])
        return total[trips.offsets[1:]] - total[trips.offsets[:-1]]

    return count_before(begin), count_before(end)


def _insert_between(
    trips: Trips, after: np.ndarray, moments: np.ndarray, added: np.ndarray
) -> Trips:
    """Adds points on the way between two others.

    Args:
        trips: The trips.
        after: The point after each new one, never the first of its trip. For
            the same one, the new points go in the order given.
        moments: When each new point is, in seconds.
        added: How many new points each trip has.

    Returns:
        The trips with the new points, which have no flags.
    """
    before = after - 1
    start = trips.seconds[before]
    share = (moments - start) / (trips.seconds[after] - start)
    # A bus waits at the point before a jump.
    share[(trips.flags[after] & TRAIL_BREAK) > 0] = 0

    def add(values: np.ndarray) -> np.ndarray:
        way = values[after] - values[before]
        return np.insert(values, after, values[before] + share * way)

    return Trips(
        offsets=trips.offsets + np.concatenate([[0], np.cumsum(added)]),
        route_index=trips.route_index,
        seconds=np.insert(trips.seconds, after, moments),
        lons=add(trips.lons),
        lats=add(trips.lats),
        distances_m=add(trips.distances_m),
        flags=np.insert(trips.flags, after, 0),
    )


def _take(
    trips: Trips, first: np.ndarray, last: np.ndarray, is_kept: np.ndarray
) -> Trips:
    """Keeps some trips, each from its point ``first`` to before ``last``."""
    counts = (last - first)[is_kept]
    offsets = np.concatenate([[0], np.cumsum(counts, dtype=np.int64)])
    begins = (trips.offsets[:-1] + first)[is_kept]
    # From the position in the new arrays to the position in the old ones.
    points = np.arange(offsets[-1]) + np.repeat(begins - offsets[:-1], counts)
    return Trips(
        offsets=offsets,
        route_index=trips.route_index[is_kept],
        seconds=trips.seconds[points],
        lons=trips.lons[points],
        lats=trips.lats[points],
        distances_m=trips.distances_m[points],
        flags=trips.flags[points],
    )
