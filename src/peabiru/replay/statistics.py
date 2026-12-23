"""Numbers of the statistics page, from the gold of a collection run.

``statistics.json`` answers the questions of ``/estatisticas/`` that
``indicators.json`` does not. As there, sums are added first and divided at
the end, and what has no data is null.

Remaining wait. For who comes to the stop at any moment and has already waited
``t``, the bus takes on average ``sum((x - t)^2) / (2 * sum(x - t))`` more, over
the headways ``x`` longer than ``t``. With ``t = 0`` it is the average wait of
the gold (docs/adr/0014). It is by line, with both directions, and only for
headways that end in ``DAYTIME``: to mix lines, or the night with the rush
hour, makes a long wait a sign of a rare bus, and exaggerates the effect.

Same headways. The ones out of service or near a terminal are left out, as in
``route_wait_hourly``. The two tables have to agree on how many each line has.

Few cases. One late bus leaves a long headway at every stop ahead of it, so
the number of headways says little. A value needs ``MIN_BUSES`` buses that
ended a headway longer than ``t``.

Even wait. What the wait would be with the same buses, evenly spaced in each
hour of each route direction: half of the mean headway.

Distance. The sum of ``route_speed_hourly``, which leaves out the ends of the
lines and the jumps. The fleet ran at least this.
"""

import datetime as dt
import json
import math
import pathlib
from typing import Any

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from peabiru.replay import indicators

#: Hours of the day of the remaining wait. The last one is not included.
DAYTIME = (6, 20)
WAITED_MINUTES = tuple(range(31))
MIN_BUSES = 5
#: Less time on the move than this does not make a line the slowest or fastest.
MIN_RANKED_SECS = 36_000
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
    content = statistics(
        _read_headways(gold_dir / "headways.parquet"),
        pd.read_parquet(gold_dir / "route_wait_hourly.parquet"),
        pd.read_parquet(gold_dir / "route_speed_hourly.parquet"),
        window_start,
        window_end,
    )
    text = json.dumps(content, allow_nan=False, separators=(",", ":"))
    out_path.write_text(text + "\n", encoding="utf-8")


def statistics(
    headways: pd.DataFrame,
    route_wait: pd.DataFrame,
    route_speed: pd.DataFrame,
    window_start: dt.datetime,
    window_end: dt.datetime,
) -> dict[str, Any]:
    """Returns the content of ``statistics.json``.

    Args:
        headways: The ``headways`` table.
        route_wait: The ``route_wait_hourly`` table.
        route_speed: The ``route_speed_hourly`` table.
        window_start: When the collection run began, with time zone.
        window_end: When it ended, with time zone.

    Returns:
        ``daytime``, ``waited_minutes``, ``lines`` (the remaining wait of each
        one), ``city`` (the waits of the whole run), ``compared`` (the lines
        of the pairs) and ``fleet`` (distance, slowest and fastest line).
    """
    headways, wait, speed = (
        _inside_window(table, window_start, window_end)
        for table in (headways, route_wait, route_speed)
    )
    speed = speed.dropna(subset=["distance_m", "duration_secs"])
    return {
        "daytime": list(DAYTIME),
        "waited_minutes": list(WAITED_MINUTES),
        "city": _waits(wait),
        "lines": _lines(headways, wait),
        "compared": {
            line: _compared(
                wait[wait["route_id"] == line], speed[speed["route_id"] == line]
            )
            for line in COMPARED_LINES
        },
        "fleet": _fleet(speed),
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


def _is_daytime(table: pd.DataFrame) -> pd.Series:
    return table["hour"].between(DAYTIME[0], DAYTIME[1], inclusive="left")


def _lines(headways: pd.DataFrame, wait: pd.DataFrame) -> list[dict[str, Any]]:
    """Returns the remaining wait of the lines that have enough buses."""
    used = headways[
        _is_daytime(headways)
        & ~headways["is_out_of_service"]
        & ~headways[_NEAR_TERMINAL]
    ]
    day_wait = wait[_is_daytime(wait)]
    _check_counts(used, day_wait)
    waits = dict(list(day_wait.groupby("route_id")))
    lines = []
    for line, rows in used.groupby("route_id"):
        secs = rows["headway_secs"].to_numpy()
        # A bus ended a headway longer than t if its longest one is.
        longest = rows.groupby("trip_key")["headway_secs"].max().to_numpy()
        remaining = [
            round(remaining_wait(secs, 60 * minutes) or 0)
            if np.count_nonzero(longest > 60 * minutes) >= MIN_BUSES
            else None
            for minutes in WAITED_MINUTES
        ]
        if remaining[0] is None:
            continue
        lines.append(
            {
                "id": line,
                "buses": len(longest),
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
            _speed_kmh(by_hour[hour]) if hour in by_hour else None
            for hour in range(24)
        ],
    }


def _fleet(speed: pd.DataFrame) -> dict[str, Any]:
    ranked = []
    for line, rows in speed.groupby("route_id"):
        kmh = _speed_kmh(rows)
        if kmh is not None and rows["duration_secs"].sum() >= MIN_RANKED_SECS:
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


def _speed_kmh(speed: pd.DataFrame) -> float | None:
    return _ratio(
        3.6 * math.fsum(speed["distance_m"]), math.fsum(speed["duration_secs"])
    )


def _ratio(numerator: float, denominator: float) -> float | None:
    return _round(numerator / denominator) if denominator > 0 else None


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, _DECIMALS)
