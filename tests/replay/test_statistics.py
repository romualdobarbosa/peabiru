"""Tests for the numbers of the statistics page."""

import datetime as dt
import pathlib

import duckdb
import numpy as np
import pandas as pd
import pytest

from peabiru.replay import statistics

SAMPLE = (
    pathlib.Path(__file__).parents[2] / "data" / "gold" / "amostra-2026-12-18"
)
DAY = dt.date(2026, 12, 22)
WINDOW = (
    dt.datetime(2026, 12, 21, 20, 5, tzinfo=dt.UTC),
    dt.datetime(2026, 12, 22, 20, 5, tzinfo=dt.UTC),
)


def _headways(*rows: tuple) -> pd.DataFrame:
    """Rows of trip, line, hour, seconds and out of service."""
    table = pd.DataFrame(
        rows,
        columns=[
            "trip_key",
            "route_id",
            "hour",
            "headway_secs",
            "is_out_of_service",
        ],
    )
    return table.assign(local_date=DAY, is_near_terminal=False)


def _wait(headways: pd.DataFrame, scheduled: float = 600.0) -> pd.DataFrame:
    """The hourly table that the gold would make of the headways."""
    used = headways[
        ~headways["is_out_of_service"] & ~headways["is_near_terminal"]
    ]
    rows = []
    for (line, hour), group in used.groupby(["route_id", "hour"]):
        secs = group["headway_secs"]
        rows.append(
            {
                "route_id": line,
                "local_date": DAY,
                "hour": hour,
                "headway_count": len(secs),
                "headway_sum_secs": secs.sum(),
                "headway_sq_sum": (secs**2).sum(),
                "scheduled_product_sum": scheduled * secs.sum(),
                "bunched_count": (secs < 0.25 * scheduled).sum(),
                "gap_count": (secs > 2 * scheduled).sum(),
            }
        )
    return pd.DataFrame(rows)


def _speed(*rows: tuple) -> pd.DataFrame:
    table = pd.DataFrame(
        rows, columns=["route_id", "hour", "distance_m", "duration_secs"]
    )
    return table.assign(local_date=DAY)


def _statistics(headways=None, speed=None):
    if headways is None:
        headways = _headways(*_buses("1000-10", 8, [600.0] * 5))
    if speed is None:
        speed = _speed(("1000-10", 8, 1000.0, 360.0))
    return statistics.statistics(
        statistics.Tables(
            headways, _wait(headways), speed, _routes(), _trips()
        ),
        *WINDOW,
    )


def _routes() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "route_id": ["1000-10", "2000-10", "3000-10", "4000-10", "4000-10"],
            "length_m": [5_000.0, 9_000.0, 9_000.0, 9_000.0, 400.0],
        }
    )


def _trips() -> pd.DataFrame:
    """One bus in all of the run, and two more from 08:00 to 08:10."""
    start, end = WINDOW
    eight = dt.datetime(2026, 12, 22, 11, 0, tzinfo=dt.UTC)
    late = eight + dt.timedelta(minutes=10)
    return pd.DataFrame(
        [(start, end), (eight, late), (eight, late)],
        columns=["started_at", "ended_at"],
    )


def _day(result: dict) -> list[dict]:
    return result["periods"]["day"]["lines"]


def _buses(line: str, hour: int, secs: list[float], first: int = 0) -> list:
    return [(first + i, line, hour, x, False) for i, x in enumerate(secs)]


def test_with_even_headways_each_minute_waited_takes_half_a_minute():
    even = np.full(10, 1200.0)
    assert statistics.remaining_wait(even, 0) == 600
    assert statistics.remaining_wait(even, 600) == 300
    assert statistics.remaining_wait(even, 1200) is None


def test_the_wait_can_grow_when_short_and_long_headways_mix():
    mixed = np.array([120.0] * 9 + [2400.0])
    # (9 * 120^2 + 2400^2) / (2 * 3480), and then only the long one is left.
    assert statistics.remaining_wait(mixed, 0) == pytest.approx(846.2, abs=0.1)
    assert statistics.remaining_wait(mixed, 300) == 1050


def test_formula_agrees_with_people_who_arrive_at_random():
    rng = np.random.default_rng(7)
    headways = rng.exponential(600, 400)
    arrivals = rng.uniform(0, headways.sum(), 400_000)
    ends = np.cumsum(headways)
    waits = ends[np.searchsorted(ends, arrivals)] - arrivals
    left = waits[waits > 480] - 480
    assert statistics.remaining_wait(headways, 480) == pytest.approx(
        left.mean(), rel=0.02
    )


def test_few_buses_give_null_however_many_stops_they_passed():
    # Four buses with a long headway at 50 stops, and 40 with a short one.
    long = [(i, "1000-10", 8, 1200.0, False) for i in range(4)] * 50
    short = _buses("1000-10", 8, [600.0] * 40, first=10) * 50
    (line,) = _day(_statistics(_headways(*long, *short)))
    assert line["buses"] == 44
    assert line["remaining_secs"][9] is not None
    assert line["remaining_secs"][10:] == [None] * 21


def test_one_gap_that_decides_the_answer_gives_null():
    # Six buses took more than 10 minutes, and one of them 134.
    rows = _buses("1000-10", 8, [660.0] * 5 + [8040.0])
    (line,) = _day(
        _statistics(
            _headways(*rows, *_buses("1000-10", 8, [600.0] * 40, first=10))
        )
    )
    assert line["remaining_secs"][0] is not None
    assert line["remaining_secs"][10] is None


def test_buses_that_weigh_the_same_all_count():
    index = np.array([0, 0, 1, 1, 2, 2])
    secs = np.array([900.0, 300.0] * 3)
    assert statistics.effective_buses(index, secs, 0) == pytest.approx(3)
    assert statistics.effective_buses(index, secs, 600) == pytest.approx(3)
    assert statistics.effective_buses(index, secs, 900) == 0


def test_the_night_has_its_own_lines():
    rows = [
        *_buses("1000-10", 8, [600.0] * 5),
        *_buses("2000-10", 0, [1800.0] * 5, first=10),
        *_buses("2000-10", 4, [60.0] * 5, first=20),
    ]
    periods = _statistics(_headways(*rows))["periods"]
    assert [line["id"] for line in periods["day"]["lines"]] == ["1000-10"]
    (night,) = periods["night"]["lines"]
    assert (night["id"], night["remaining_secs"][0]) == ("2000-10", 900)
    assert periods["night"]["hours"] == [0, 4]


def test_night_and_out_of_service_stay_out_of_the_remaining_wait():
    rows = [
        *_buses("1000-10", 6, [600.0] * 5),
        *_buses("1000-10", 5, [3600.0] * 5, first=10),
        *_buses("1000-10", 20, [3600.0] * 5, first=20),
        (30, "1000-10", 8, 9000.0, True),
    ]
    (line,) = _day(_statistics(_headways(*rows)))
    assert line["remaining_secs"][0] == 300
    assert line["even_secs"] == 300


def test_near_a_terminal_stays_out_of_the_remaining_wait():
    headways = _headways(
        *_buses("1000-10", 8, [600.0] * 5),
        *_buses("1000-10", 8, [9000.0] * 5, first=10),
    )
    headways["is_near_terminal"] = headways["headway_secs"] == 9000
    (line,) = _day(_statistics(headways))
    assert line["buses"] == 5
    assert line["remaining_secs"][0] == 300


def test_tables_that_count_other_headways_are_refused():
    headways = _headways(*_buses("1000-10", 8, [600.0] * 5))
    wait = _wait(headways)
    headways.loc[0, "is_near_terminal"] = True
    speed = _speed(("1000-10", 8, 1000.0, 360.0))
    tables = statistics.Tables(headways, wait, speed, _routes(), _trips())
    with pytest.raises(ValueError, match="1000-10 has 4 and 5"):
        statistics.statistics(tables, *WINDOW)


def test_even_wait_is_measured_inside_each_hour_and_line():
    rows = [
        *_buses("1000-10", 8, [60.0, 1140.0]),
        *_buses("2000-10", 8, [1200.0], first=10),
    ]
    city = _statistics(_headways(*rows))["city"]
    # Means of 600 and 1200, weighing by 1200 s each: (600 + 1200) / 2 / 2.
    assert city["even_secs"] == 450
    assert city["average_secs"] == pytest.approx(
        (60**2 + 1140**2 + 1200**2) / 4800, abs=1e-3
    )
    assert city["bunched_share"] == pytest.approx(1 / 3, abs=1e-3)


def test_slowest_and_fastest_need_time_on_the_move_and_length():
    result = _statistics(
        speed=_speed(
            ("1000-10", 8, 100_000.0, 36_000.0),
            ("2000-10", 8, 200_000.0, 36_000.0),
            ("3000-10", 8, 10.0, 60.0),
            ("4000-10", 8, 1_000.0, 36_000.0),
        )
    )
    fleet = result["fleet"]
    del fleet["most"], fleet["fewest"]
    assert fleet == {
        "distance_km": 301,
        "ranked_lines": 2,
        "slowest": {"id": "1000-10", "speed_kmh": 10.0},
        "fastest": {"id": "2000-10", "speed_kmh": 20.0},
    }


def test_most_and_fewest_buses_at_the_same_time():
    fleet = _statistics()["fleet"]
    assert fleet["most"] == {"time": "08:00", "buses": 3}
    assert fleet["fewest"] == {"time": "17:05", "buses": 1}


def test_an_hour_with_little_time_has_no_speed():
    speed = _speed(
        ("6450-10", 3, 0.0, 1_700.0), ("6450-10", 8, 10_000.0, 1_800.0)
    )
    hourly = _statistics(speed=speed)["compared"]["6450-10"]["hourly_speed_kmh"]
    assert (hourly[3], hourly[8]) == (None, 20.0)


def test_compared_lines_without_data_are_null():
    line = _statistics()["compared"]["6450-10"]
    assert line["speed_kmh"] is None
    assert line["hourly_speed_kmh"] == [None] * 24


@pytest.mark.skipif(not SAMPLE.is_dir(), reason="needs the local gold")
def test_sample_agrees_with_duckdb(tmp_path):
    # From before is_near_terminal, in both tables.
    headways = statistics._read_headways(SAMPLE / "headways.parquet")
    window = (
        dt.datetime(2026, 12, 18, 16, 14, tzinfo=dt.UTC),
        dt.datetime(2026, 12, 18, 18, 14, tzinfo=dt.UTC),
    )
    tables = statistics.Tables(
        headways,
        pd.read_parquet(SAMPLE / "route_wait_hourly.parquet"),
        pd.read_parquet(SAMPLE / "route_speed_hourly.parquet"),
        pd.read_parquet(SAMPLE / "route_directions.parquet"),
        pd.read_parquet(SAMPLE / "replay_trips.parquet"),
    )
    result = statistics.statistics(tables, *window)
    expected = duckdb.sql(
        f"""
        with buses as (
            select route_id, trip_key, sum(headway_secs - 600) as w,
                   sum(power(headway_secs - 600, 2)) as squares
            from '{SAMPLE / "headways.parquet"}'
            where not is_out_of_service and headway_secs > 600
              and hour between 13 and 15
            group by all
        )
        select route_id, sum(squares) / (2 * sum(w))
        from buses
        group by route_id having power(sum(w), 2) / sum(w * w) >= 5
        """
    ).fetchall()
    actual = {
        line["id"]: line["remaining_secs"][10]
        for line in _day(result)
        if line["remaining_secs"][10] is not None
    }
    assert actual == pytest.approx(dict(expected), abs=0.51)
