"""Tests for the indicators of the city by hour of the day.

The sample is checked against the same sums made in DuckDB, written from
docs/spec/SPEC-gold.md and not from the code.
"""

import datetime as dt
import json
import pathlib

import duckdb
import pandas as pd
import pytest

from peabiru.replay import indicators

DATA = pathlib.Path(__file__).parents[2] / "data"
SAMPLE = DATA / "gold" / "amostra-2026-12-18"
needs_sample = pytest.mark.skipif(
    not SAMPLE.is_dir(),
    reason=f"needs the local gold, out of git: {SAMPLE}",
)

DAY = dt.date(2026, 12, 21)
NEXT_DAY = dt.date(2026, 12, 22)
UTC = dt.UTC
# From 17:05 to 17:05 of the next day, in São Paulo.
FULL_DAY = (
    dt.datetime(2026, 12, 21, 20, 5, tzinfo=UTC),
    dt.datetime(2026, 12, 22, 20, 5, tzinfo=UTC),
)
# From 13:14 to 15:14, in São Paulo.
SAMPLE_WINDOW = (
    dt.datetime(2026, 12, 18, 16, 14, tzinfo=UTC),
    dt.datetime(2026, 12, 18, 18, 14, tzinfo=UTC),
)
INDICATORS = [
    "speed_kmh",
    "corridor_speed_kmh",
    "outside_corridor_speed_kmh",
    "average_wait_secs",
    "scheduled_wait_secs",
]


def _speed(*rows: tuple) -> pd.DataFrame:
    """Rows of route: date, hour, meters and seconds."""
    return pd.DataFrame(
        rows, columns=["local_date", "hour", "distance_m", "duration_secs"]
    )


def _corridors(*rows: tuple) -> pd.DataFrame:
    """The same, with the corridor first (None is outside all of them)."""
    table = pd.DataFrame(
        rows,
        columns=[
            "corridor_id",
            "local_date",
            "hour",
            "distance_m",
            "duration_secs",
        ],
    )
    return table.astype({"corridor_id": "Int64"})


def _wait(*rows: tuple) -> pd.DataFrame:
    """Rows of date, hour, and the three sums of the headways."""
    return pd.DataFrame(
        rows,
        columns=[
            "local_date",
            "hour",
            "headway_sum_secs",
            "headway_sq_sum",
            "scheduled_product_sum",
        ],
    )


def _hours(
    speed: pd.DataFrame | None = None,
    corridors: pd.DataFrame | None = None,
    wait: pd.DataFrame | None = None,
    window: tuple[dt.datetime, dt.datetime] = FULL_DAY,
) -> list[dict]:
    return indicators.city_hours(
        _speed() if speed is None else speed,
        _corridors() if corridors is None else corridors,
        _wait() if wait is None else wait,
        *window,
    )


def test_routes_a_and_b_of_the_spec_weigh_by_what_they_ran():
    hours = _hours(
        _speed((NEXT_DAY, 14, 10_000, 3600), (NEXT_DAY, 14, 1000, 180))
    )
    # 11 km in 63 min, and not the 15 km/h of the mean of the two speeds.
    assert hours[14]["speed_kmh"] == pytest.approx(11 / (63 / 60), abs=5e-4)


def test_wait_divides_the_sums_of_every_route():
    # Headways of 600 and 1200 s in one route and of 300 s in the other, all
    # with 600 s scheduled.
    hours = _hours(
        wait=_wait(
            (NEXT_DAY, 8, 1800.0, 600.0**2 + 1200.0**2, 1800.0 * 600),
            (NEXT_DAY, 8, 300.0, 300.0**2, 300.0 * 600),
        )
    )
    assert hours[8]["average_wait_secs"] == 450.0  # 1,890,000 / 4,200
    assert hours[8]["scheduled_wait_secs"] == 300.0


def test_corridors_are_added_and_kept_apart_from_the_rest():
    hours = _hours(
        corridors=_corridors(
            (1, NEXT_DAY, 9, 5000, 900),
            (2, NEXT_DAY, 9, 1000, 900),
            (None, NEXT_DAY, 9, 2000, 720),
        )
    )
    assert hours[9]["corridor_speed_kmh"] == 12.0
    assert hours[9]["outside_corridor_speed_kmh"] == 10.0
    assert hours[9]["speed_kmh"] is None


def test_there_are_24_hours_and_the_ones_without_data_are_null():
    hours = _hours(_speed((NEXT_DAY, 0, 1000, 360)))
    assert [hour["hour"] for hour in hours] == list(range(24))
    assert hours[0]["speed_kmh"] == 10.0
    assert all(hour[name] is None for hour in hours[1:] for name in INDICATORS)


def test_hour_in_two_dates_adds_both_parts():
    hours = _hours(
        _speed((DAY, 17, 9000, 3000), (NEXT_DAY, 17, 1000, 600)),
        _corridors((1, DAY, 17, 9000, 3000), (1, NEXT_DAY, 17, 1000, 600)),
        _wait(
            (DAY, 17, 600.0, 360_000.0, 180_000.0),
            (NEXT_DAY, 17, 200.0, 40_000.0, 60_000.0),
        ),
    )
    assert hours[17]["speed_kmh"] == 10.0  # not 8.4, the mean of 10.8 and 6
    assert hours[17]["corridor_speed_kmh"] == 10.0
    assert hours[17]["average_wait_secs"] == 250.0
    assert hours[17]["scheduled_wait_secs"] == 150.0


def test_midnight_splits_the_dates_and_not_the_window():
    hours = _hours(
        _speed(
            (DAY, 23, 1000, 360),
            (NEXT_DAY, 0, 2000, 360),
            # The other ends of the two dates are outside the window.
            (DAY, 0, 9000, 360),
            (NEXT_DAY, 23, 9000, 360),
        )
    )
    assert hours[23]["speed_kmh"] == 10.0
    assert hours[0]["speed_kmh"] == 20.0


def test_hours_that_do_not_cross_the_window_are_left_out():
    hours = _hours(
        _speed(
            (DAY, 12, 1000, 360),
            (DAY, 13, 1000, 360),
            (DAY, 15, 1000, 360),
            (DAY, 16, 1000, 360),
            (NEXT_DAY, 14, 1000, 360),
        ),
        window=(
            dt.datetime(2026, 12, 21, 16, 59, tzinfo=UTC),  # 13:59
            dt.datetime(2026, 12, 21, 19, 0, tzinfo=UTC),  # 16:00
        ),
    )
    with_data = [h["hour"] for h in hours if h["speed_kmh"] is not None]
    assert with_data == [13, 15]


def test_no_time_is_null_and_standing_still_is_zero():
    hours = _hours(
        _speed((NEXT_DAY, 3, 0.0, 0.0), (NEXT_DAY, 4, 0.0, 600.0)),
        wait=_wait((NEXT_DAY, 3, 0.0, 0.0, 0.0)),
    )
    assert hours[3]["speed_kmh"] is None
    assert hours[3]["average_wait_secs"] is None
    assert hours[3]["scheduled_wait_secs"] is None
    assert hours[4]["speed_kmh"] == 0.0


def test_missing_sum_does_not_leave_its_weight_behind():
    missing = float("nan")
    hours = _hours(
        wait=_wait(
            (NEXT_DAY, 5, 600.0, 360_000.0, missing),
            (NEXT_DAY, 6, 600.0, 360_000.0, missing),
            (NEXT_DAY, 6, 400.0, 160_000.0, 240_000.0),
        )
    )
    assert hours[5]["average_wait_secs"] == 300.0
    assert hours[5]["scheduled_wait_secs"] is None
    assert hours[6]["scheduled_wait_secs"] == 300.0


@pytest.mark.parametrize(
    "window",
    [
        (dt.datetime(2026, 12, 21, 17, 5), dt.datetime(2026, 12, 22, 17, 5)),
        (FULL_DAY[1], FULL_DAY[0]),
        (FULL_DAY[0], FULL_DAY[0]),
    ],
    ids=["without zone", "reversed", "empty"],
)
def test_bad_window_is_refused(window):
    with pytest.raises(ValueError, match="window"):
        _hours(window=window)


def _write_gold(directory: pathlib.Path, *, reverse: bool = False) -> None:
    directory.mkdir()
    tables = {
        "route_speed_hourly": _speed(
            (DAY, 18, 0.1, 0.3), (DAY, 18, 1e9, 0.7), (DAY, 18, 0.2, 1e8)
        ),
        "corridor_speed_hourly": _corridors((None, DAY, 18, 1000, 300)),
        "route_wait_hourly": _wait((DAY, 18, 600.0, 360_000.0, 360_000.0)),
    }
    for name, table in tables.items():
        rows = table.iloc[::-1] if reverse else table
        rows.to_parquet(directory / f"{name}.parquet", index=False)


def test_file_is_strict_json_with_the_same_bytes_in_any_row_order(tmp_path):
    _write_gold(tmp_path / "gold")
    _write_gold(tmp_path / "reversed", reverse=True)
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    indicators.write_indicators(tmp_path / "gold", *FULL_DAY, first)
    indicators.write_indicators(tmp_path / "reversed", *FULL_DAY, second)
    assert first.read_bytes() == second.read_bytes()

    def refuse(constant: str) -> None:
        raise AssertionError(f"{constant} is not JSON")

    content = json.loads(first.read_text("utf-8"), parse_constant=refuse)
    assert len(content["hours"]) == 24
    assert content["hours"][18]["outside_corridor_speed_kmh"] == 12.0
    assert content["hours"][18]["corridor_speed_kmh"] is None


# Every sum by hour of the day, only with the hours that touch the window.
_EXPECTED = """
with speed as (
    select hour, sum(distance_m) as m, sum(duration_secs) as s
    from read_parquet('{gold}/route_speed_hourly.parquet')
    where {in_window} group by hour
),
corridor as (
    select
        hour,
        sum(distance_m) filter (corridor_id is not null) as in_m,
        sum(duration_secs) filter (corridor_id is not null) as in_s,
        sum(distance_m) filter (corridor_id is null) as out_m,
        sum(duration_secs) filter (corridor_id is null) as out_s
    from read_parquet('{gold}/corridor_speed_hourly.parquet')
    where {in_window} group by hour
),
wait as (
    select
        hour,
        sum(headway_sum_secs) as total,
        sum(headway_sq_sum) as squares,
        sum(scheduled_product_sum) as scheduled
    from read_parquet('{gold}/route_wait_hourly.parquet')
    where {in_window} group by hour
)
select
    clock.hour::int,
    3.6 * m / nullif(s, 0),
    3.6 * in_m / nullif(in_s, 0),
    3.6 * out_m / nullif(out_s, 0),
    squares / nullif(2 * total, 0),
    scheduled / nullif(2 * total, 0)
from range(24) as clock(hour)
left join speed using (hour)
left join corridor using (hour)
left join wait using (hour)
order by 1
"""
# The window in local time, as the gold keeps it: 13:14 to 15:14.
_IN_WINDOW = """
local_date + to_hours(hour) < timestamp '2026-12-18 15:14:00'
and local_date + to_hours(hour + 1) > timestamp '2026-12-18 13:14:00'
"""


@needs_sample
def test_sample_matches_the_same_sums_in_duckdb(tmp_path):
    path = tmp_path / "indicators.json"
    indicators.write_indicators(SAMPLE, *SAMPLE_WINDOW, path)
    hours = json.loads(path.read_text("utf-8"))["hours"]
    query = _EXPECTED.format(gold=SAMPLE, in_window=_IN_WINDOW)
    expected = duckdb.sql(query).fetchall()
    assert len(expected) == len(hours) == 24
    for hour, (number, *values) in zip(hours, expected, strict=True):
        assert hour["hour"] == number
        assert [hour[name] for name in INDICATORS] == [
            None if value is None else pytest.approx(value, abs=5.1e-4)
            for value in values
        ]
    with_data = [h["hour"] for h in hours if h["speed_kmh"] is not None]
    assert with_data == [13, 14, 15]
