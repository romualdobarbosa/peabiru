"""Indicators of the whole city for each hour of the day of the replay.

``indicators.json`` has 24 entries, one per hour of the day in São Paulo, from
0 to 23. They come from the hourly tables of the gold (docs/spec/SPEC-gold.md),
which have one row per route direction or corridor. Each indicator adds the
parts of every row and divides at the end, so a route weighs by how much it
ran. The mean of the hourly values is never used.

Hours. A 24 h collection run begins and ends in the same hour of the day, on
two dates. That hour adds the parts of both. A local hour that does not cross
the window of the run is left out: its rows come from readings that SPTrans
delivered hours late, too few to stand for the city. The tables are by hour,
so late readings inside the first hour of the run cannot be told apart, and
stay.

Nulls. An hour without rows, or whose divisor is zero, is null and never zero.
Zero is a value only when buses were measured and none moved.

Corridors. A movement that enters or leaves a corridor is in the speed of the
city, but neither inside nor outside, as in the gold.

Same bytes. The sums do not depend on the order of the rows, and the values
have ``_DECIMALS`` decimals, which also hides the last digits that change from
one ``dbt build`` to another.
"""

from collections.abc import Iterable
import datetime as dt
import json
import math
import pathlib

import pandas as pd

from peabiru.collector import explode

_HOURS_PER_DAY = 24
_MPS_TO_KMH = 3.6
_DECIMALS = 3


def write_indicators(
    gold_dir: pathlib.Path,
    window_start: dt.datetime,
    window_end: dt.datetime,
    out_path: pathlib.Path,
) -> None:
    """Writes ``indicators.json`` from the gold of a collection run.

    Args:
        gold_dir: The folder that ``peabiru export-gold`` wrote.
        window_start: When the collection run began, with time zone.
        window_end: When it ended, with time zone.
        out_path: The file to write, in a folder that exists.

    Raises:
        ValueError: If the window has no time zone or does not end after it
            begins.
        OSError: If a table is missing or writing fails.
    """
    hours = city_hours(
        pd.read_parquet(gold_dir / "route_speed_hourly.parquet"),
        pd.read_parquet(gold_dir / "corridor_speed_hourly.parquet"),
        pd.read_parquet(gold_dir / "route_wait_hourly.parquet"),
        window_start,
        window_end,
    )
    text = json.dumps({"hours": hours}, allow_nan=False, indent=2)
    out_path.write_text(text + "\n", encoding="utf-8")


def city_hours(
    route_speed: pd.DataFrame,
    corridor_speed: pd.DataFrame,
    route_wait: pd.DataFrame,
    window_start: dt.datetime,
    window_end: dt.datetime,
) -> list[dict[str, int | float | None]]:
    """Adds the hourly tables of the gold into the hours of the city.

    Args:
        route_speed: The ``route_speed_hourly`` table.
        corridor_speed: The ``corridor_speed_hourly`` table, where a null
            ``corridor_id`` is outside every corridor.
        route_wait: The ``route_wait_hourly`` table.
        window_start: When the collection run began, with time zone.
        window_end: When it ended, with time zone.

    Returns:
        24 entries, from hour 0 to 23, with ``hour``, ``speed_kmh``,
        ``corridor_speed_kmh``, ``outside_corridor_speed_kmh``,
        ``average_wait_secs`` and ``scheduled_wait_secs``. The ones without
        data are None.

    Raises:
        ValueError: If the window has no time zone or does not end after it
            begins.
    """
    if window_start.tzinfo is None or window_end.tzinfo is None:
        raise ValueError("the window of the run needs a time zone")
    if window_start >= window_end:
        raise ValueError(
            f"the window of the run ends at {window_end}, not after it "
            f"begins, at {window_start}"
        )
    speed, corridor, wait = (
        _inside_window(table, window_start, window_end)
        for table in (route_speed, corridor_speed, route_wait)
    )
    is_outside = corridor["corridor_id"].isna()
    columns = {
        "speed_kmh": _speed_kmh(speed),
        "corridor_speed_kmh": _speed_kmh(corridor[~is_outside]),
        "outside_corridor_speed_kmh": _speed_kmh(corridor[is_outside]),
        "average_wait_secs": _wait_secs(wait, "headway_sq_sum"),
        "scheduled_wait_secs": _wait_secs(wait, "scheduled_product_sum"),
    }
    return [
        {"hour": hour}
        | {name: values.get(hour) for name, values in columns.items()}
        for hour in range(_HOURS_PER_DAY)
    ]


def _inside_window(
    table: pd.DataFrame, start: dt.datetime, end: dt.datetime
) -> pd.DataFrame:
    """Keeps the rows whose local hour has some of the window in it."""

    def crosses(date: dt.date, hour: int) -> bool:
        begins = dt.datetime.combine(
            date, dt.time(hour), tzinfo=explode.SAO_PAULO
        )
        return begins < end and begins + dt.timedelta(hours=1) > start

    is_inside = [
        crosses(date, hour)
        for date, hour in zip(table["local_date"], table["hour"], strict=True)
    ]
    return table[pd.Series(is_inside, index=table.index, dtype="bool")]


def _speed_kmh(table: pd.DataFrame) -> dict[int, float]:
    return _ratio_by_hour(table, "distance_m", "duration_secs", _MPS_TO_KMH)


def _wait_secs(table: pd.DataFrame, weighted_sum: str) -> dict[int, float]:
    return _ratio_by_hour(table, weighted_sum, "headway_sum_secs", 1 / 2)


def _ratio_by_hour(
    table: pd.DataFrame, numerator: str, denominator: str, factor: float
) -> dict[int, float]:
    """Divides the sums of two columns, without the hours that cannot be."""
    # A row that lacks one of the parts cannot weigh with the other.
    known = table.dropna(subset=[numerator, denominator])
    ratios = {}
    for hour, rows in known.groupby("hour"):
        divisor = _exact_sum(rows[denominator])
        if divisor > 0:
            ratio = factor * _exact_sum(rows[numerator]) / divisor
            ratios[int(hour)] = round(ratio, _DECIMALS)
    return ratios


def _exact_sum(values: Iterable[float]) -> float:
    """Adds without rounding on the way, so the order does not matter."""
    return math.fsum(values)
