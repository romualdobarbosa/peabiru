"""Numbers of the statistics page, from the gold of a collection run.

``statistics.json`` answers the questions of ``/estatisticas/`` that
``indicators.json`` does not. As there, sums are added first and divided at
the end, and what has no data is null.

Remaining wait. For who comes to the stop at any moment and has already waited
``t``, the bus takes on average ``sum((x - t)^2) / (2 * sum(x - t))`` more, over
the headways ``x`` longer than ``t``. With ``t = 0`` it is the average wait of
the gold (docs/adr/0014). It is by line, with both directions, and apart for
the headways that end in each of the ``PERIODS``: to mix lines, or the night
with the rush hour, makes a long wait a sign of a rare bus, and exaggerates
the effect. Inside a period some of that is left.

Same headways. The ones out of service or near a terminal are left out, as in
``route_wait_hourly``. The two tables have to agree on how many each line has.

Few cases. One late bus leaves a long headway at every stop ahead of it, so
the number of headways says little. The people who waited ``t`` are shared by
the buses that they end up taking, each with a weight ``w = sum(x - t)``. A
value needs ``MIN_BUSES`` effective buses, ``sum(w)^2 / sum(w^2)``: as many as
the real ones when all weigh the same, and near one when a single gap decides.

Even wait. What the wait would be with the same buses, evenly spaced in each
hour of each route direction: half of the mean headway.

Distance. The sum of ``route_speed_hourly``, which leaves out the ends of the
lines and the jumps. The fleet ran at least this.

Most and fewest buses. The trips under way at each whole minute of the run, as
in the counter of the map. A bus that waits with the sign of a line on counts.
In a tie, the first minute.

Slowest and fastest. Only lines with ``MIN_RANKED_M`` in each direction. In the
shorter ones the gold cuts less than 500 m of each end, and the wait at the
terminal counts as traffic.
"""

import dataclasses
import datetime as dt
import json
import math
import pathlib
from typing import Any

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from peabiru.collector import explode
from peabiru.replay import indicators

#: Hours of the day of each period. The last one is not included.
PERIODS = {"day": (6, 20), "night": (0, 4)}
WAITED_MINUTES = tuple(range(31))
MIN_BUSES = 5
#: Less time on the move than this does not make a line the slowest or fastest.
MIN_RANKED_SECS = 36_000
MIN_RANKED_M = 5_000
#: Less time on the move than this does not give the speed of a line in an hour.
MIN_HOUR_SECS = 1_800
#: The pairs of docs/adr/0007.
COMPARED_LINES = (
    "6450-10",
    "172R-10",
    "5105-10",
    "2730-10",
    "6200-10",
    "5300-10",
    "3459-10",
    "4313-10",
    "6000-10",
    "576C-10",
)

_DECIMALS = 3
_HEADWAY_COLUMNS = [
    "trip_key",
    "route_id",
    "local_date",
    "hour",
    "headway_secs",
    "is_out_of_service",
]
_NEAR_TERMINAL = "is_near_terminal"


@dataclasses.dataclass(frozen=True)
class Tables:
    """What the statistics read from the gold.

    Attributes:
        headways: The ``headways`` table.
        wait: The ``route_wait_hourly`` table.
        speed: The ``route_speed_hourly`` table.
        routes: The ``length_m`` of ``route_directions``.
        trips: The start and the end of each one of ``replay_trips``.
    """

    headways: pd.DataFrame
    wait: pd.DataFrame
    speed: pd.DataFrame
    routes: pd.DataFrame
    trips: pd.DataFrame


def write_statistics(
    gold_dir: pathlib.Path,
    window_start: dt.datetime,
    window_end: dt.datetime,
    out_path: pathlib.Path,
) -> None:
    """Writes ``statistics.json`` from the gold of a collection run.

    Args:
        gold_dir: The folder that ``peabiru export-gold`` wrote.
        window_start: When the collection run began, with time zone.
        window_end: When it ended, with time zone.
        out_path: The file to write, in a folder that exists.

    Raises:
        ValueError: If the tables do not agree on the headways of a line.
        OSError: If a table is missing or writing fails.
    """
    tables = Tables(
        headways=_read_headways(gold_dir / "headways.parquet"),
        wait=pd.read_parquet(gold_dir / "route_wait_hourly.parquet"),
        speed=pd.read_parquet(gold_dir / "route_speed_hourly.parquet"),
        routes=pd.read_parquet(
            gold_dir / "route_directions.parquet",
            columns=["route_id", "length_m"],
        ),
        trips=pd.read_parquet(
            gold_dir / "replay_trips.parquet",
            columns=["started_at", "ended_at"],
        ),
    )
    content = statistics(tables, window_start, window_end)
    text = json.dumps(content, allow_nan=False, separators=(",", ":"))
    out_path.write_text(text + "\n", encoding="utf-8")


def statistics(
    tables: Tables, window_start: dt.datetime, window_end: dt.datetime
) -> dict[str, Any]:
    """Returns the content of ``statistics.json``.

    Args:
        tables: The tables of the gold.
        window_start: When the collection run began, with time zone.
        window_end: When it ended, with time zone.

    Returns:
        ``waited_minutes``, ``periods`` (the hours of each one and the
        remaining wait of its lines), ``city`` (the waits of the whole run),
        ``compared`` (the lines of the pairs) and ``fleet`` (distance, slowest
        and fastest line, and when there were most and fewest buses).

    Raises:
        ValueError: If ``headways`` and ``wait`` do not agree on how
            many headways a line has.
    """
    headways, wait, speed = (
        _inside_window(table, window_start, window_end)
        for table in (tables.headways, tables.wait, tables.speed)
    )
    headways = headways[
        ~headways["is_out_of_service"] & ~headways[_NEAR_TERMINAL]
    ]
    _check_counts(headways, wait)
    speed = speed.dropna(subset=["distance_m", "duration_secs"])
    return {
        "waited_minutes": list(WAITED_MINUTES),
        "city": _waits(wait),
        "periods": {
            name: {
                "hours": list(hours),
                "lines": _lines(_during(headways, hours), _during(wait, hours)),
            }
            for name, hours in PERIODS.items()
        },
        "compared": {
            line: _compared(
                wait[wait["route_id"] == line], speed[speed["route_id"] == line]
            )
            for line in COMPARED_LINES
        },
        "fleet": _fleet(speed, tables.routes)
        | _busiest(tables.trips, window_start, window_end),
    }


def _read_headways(path: pathlib.Path) -> pd.DataFrame:
    """Reads the headways, also of a gold from before ``is_near_terminal``.

    There ``route_wait_hourly`` counted the ones near a terminal too.
    """
    if _NEAR_TERMINAL in pq.read_schema(path).names:
        return pd.read_parquet(
            path, columns=[*_HEADWAY_COLUMNS, _NEAR_TERMINAL]
        )
    headways = pd.read_parquet(path, columns=_HEADWAY_COLUMNS)
    return headways.assign(**{_NEAR_TERMINAL: False})


def remaining_wait(
    headway_secs: np.ndarray, waited_secs: float
) -> float | None:
    """Returns the average wait that is left, or None if no headway is longer.

    Args:
        headway_secs: The headways, in any order.
        waited_secs: How long the person has been at the stop.
    """
    left = np.sort(headway_secs[headway_secs > waited_secs]) - waited_secs
    if not left.size:
        return None
    return float(np.sum(left**2) / (2 * np.sum(left)))


def _inside_window(
    table: pd.DataFrame, start: dt.datetime, end: dt.datetime
) -> pd.DataFrame:
    """The rule of the indicators, looking only once at each hour."""
    key = ["local_date", "hour"]
    hours = indicators._inside_window(table[key].drop_duplicates(), start, end)
    return table.merge(hours, on=key)


def _during(table: pd.DataFrame, hours: tuple[int, int]) -> pd.DataFrame:
    return table[table["hour"].between(*hours, inclusive="left")]


def effective_buses(
    trip_index: np.ndarray, headway_secs: np.ndarray, waited_secs: float
) -> float:
    """Returns among how many buses the people who waited are shared.

    Args:
        trip_index: The bus that ended each headway, from zero on.
        headway_secs: The headways, in the same order.
        waited_secs: How long the people have been at the stop.
    """
    left = np.maximum(headway_secs - waited_secs, 0)
    weights = np.bincount(trip_index, weights=left)
    total = weights.sum()
    return float(total**2 / np.sum(weights**2)) if total > 0 else 0.0


def _lines(headways: pd.DataFrame, wait: pd.DataFrame) -> list[dict[str, Any]]:
    """Returns the remaining wait of the lines that have enough buses."""
    waits = dict(list(wait.groupby("route_id")))
    lines = []
    # In one order, so that the sums do not change from a gold to another.
    ordered = headways.sort_values(["trip_key", "headway_secs"])
    for line, rows in ordered.groupby("route_id"):
        secs = rows["headway_secs"].to_numpy()
        trips, index = np.unique(rows["trip_key"], return_inverse=True)
        remaining = [
            round(remaining_wait(secs, 60 * minutes) or 0)
            if effective_buses(index, secs, 60 * minutes) >= MIN_BUSES
            else None
            for minutes in WAITED_MINUTES
        ]
        if remaining[0] is None:
            continue
        lines.append(
            {
                "id": line,
                "buses": len(trips),
                "even_secs": round(_waits(waits[line])["even_secs"] or 0),
                "remaining_secs": remaining,
            }
        )
    return lines


def _check_counts(used: pd.DataFrame, wait: pd.DataFrame) -> None:
    """Makes sure that both tables count the same headways in each line."""
    here = used.groupby("route_id").size().to_dict()
    there = wait.groupby("route_id")["headway_count"].sum().to_dict()
    wrong = sorted(
        line
        for line in here.keys() | there.keys()
        if here.get(line, 0) != there.get(line, 0)
    )
    if wrong:
        line = wrong[0]
        raise ValueError(
            f"headways and route_wait_hourly do not agree in {len(wrong)} "
            f"lines; {line} has {here.get(line, 0)} and {there.get(line, 0)}"
        )


def _waits(wait: pd.DataFrame) -> dict[str, float | None]:
    """Adds rows of ``route_wait_hourly`` into the waits of all of them."""
    total = math.fsum(wait["headway_sum_secs"])
    count = int(wait["headway_count"].sum())
    even = wait["headway_sum_secs"] ** 2 / wait["headway_count"]
    known = wait.dropna(subset=["scheduled_product_sum"])
    return {
        "even_secs": _ratio(math.fsum(even), 2 * total),
        "average_secs": _ratio(math.fsum(wait["headway_sq_sum"]), 2 * total),
        "scheduled_secs": _ratio(
            math.fsum(known["scheduled_product_sum"]),
            2 * math.fsum(known["headway_sum_secs"]),
        ),
        "bunched_share": _ratio(int(wait["bunched_count"].sum()), count),
        "gap_share": _ratio(int(wait["gap_count"].sum()), count),
    }


def _compared(wait: pd.DataFrame, speed: pd.DataFrame) -> dict[str, Any]:
    by_hour = dict(list(speed.groupby("hour")))
    return _waits(wait) | {
        "speed_kmh": _speed_kmh(speed),
        "hourly_speed_kmh": [
            _speed_kmh(by_hour[hour])
            if hour in by_hour
            and by_hour[hour]["duration_secs"].sum() >= MIN_HOUR_SECS
            else None
            for hour in range(24)
        ],
    }


def _fleet(speed: pd.DataFrame, routes: pd.DataFrame) -> dict[str, Any]:
    shortest = routes.groupby("route_id")["length_m"].min()
    long_lines = set(shortest.index[shortest >= MIN_RANKED_M])
    ranked = []
    for line, rows in speed.groupby("route_id"):
        kmh = _speed_kmh(rows)
        has_time = rows["duration_secs"].sum() >= MIN_RANKED_SECS
        if line in long_lines and has_time and kmh is not None:
            ranked.append((kmh, line))
    ends = {"slowest": min(ranked), "fastest": max(ranked)} if ranked else {}
    return {
        "distance_km": round(math.fsum(speed["distance_m"]) / 1000),
        "ranked_lines": len(ranked),
    } | {
        name: {"id": ends[name][1], "speed_kmh": ends[name][0]}
        if name in ends
        else None
        for name in ("slowest", "fastest")
    }


def _busiest(
    trips: pd.DataFrame, start: dt.datetime, end: dt.datetime
) -> dict[str, dict[str, Any]]:
    """Returns when the most and the fewest buses ran at the same time."""
    minutes = pd.date_range(
        pd.Timestamp(start.astimezone(dt.UTC)).ceil("min"),
        pd.Timestamp(end.astimezone(dt.UTC)),
        freq="min",
    )
    starts = pd.DatetimeIndex(trips["started_at"].sort_values())
    ends = pd.DatetimeIndex(trips["ended_at"].sort_values())
    buses = starts.tz_convert("UTC").searchsorted(
        minutes, side="right"
    ) - ends.tz_convert("UTC").searchsorted(minutes, side="left")
    return {
        name: {
            "time": minutes[index]
            .tz_convert(explode.SAO_PAULO)
            .strftime("%H:%M"),
            "buses": int(buses[index]),
        }
        for name, index in (
            ("most", int(np.argmax(buses))),
            ("fewest", int(np.argmin(buses))),
        )
    }


def _speed_kmh(speed: pd.DataFrame) -> float | None:
    return _ratio(
        3.6 * math.fsum(speed["distance_m"]), math.fsum(speed["duration_secs"])
    )


def _ratio(numerator: float, denominator: float) -> float | None:
    return _round(numerator / denominator) if denominator > 0 else None


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, _DECIMALS)
