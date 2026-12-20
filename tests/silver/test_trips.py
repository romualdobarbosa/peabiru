"""Tests for the trips and the jumps of each vehicle."""

from collections.abc import Sequence

import geopandas as gpd
import hypothesis
import hypothesis.strategies
import numpy as np
import pandas as pd
import pytest
import shapely

from peabiru.silver import progress
from peabiru.silver import settings
from peabiru.silver import trips

RUN = "run-1"
START = pd.Timestamp("2026-12-18T16:00:00Z")
LENGTH_M = 10_000
# Straight streets, so that x is the distance along the route. Route "C" is
# not here: the split left it out.
ROUTES = gpd.GeoDataFrame(
    {
        "route_id": ["A", "A", "B", "short"],
        "direction_id": [0, 1, 0, 0],
        "length_m": [LENGTH_M, LENGTH_M, LENGTH_M, 1000],
    },
    geometry=[
        shapely.LineString([(0, 0), (LENGTH_M, 0)]),
        shapely.LineString([(LENGTH_M, 0), (0, 0)]),
        shapely.LineString([(0, 0), (LENGTH_M, 0)]),
        shapely.LineString([(0, 0), (1000, 0)]),
    ],
    crs="EPSG:31983",
)


def _at(  # noqa: PLR0913
    xs: Sequence[float],
    *,
    ys: Sequence[float] | float = 0.0,
    seconds: Sequence[float] | None = None,
    route_id: str | Sequence[str] = "A",
    direction_id: int | Sequence[int] = 0,
    vehicle_id: str = "v1",
) -> pd.DataFrame:
    """Readings of one vehicle along the street, 45 s apart."""
    if seconds is None:
        seconds = [45 * i for i in range(len(xs))]
    return pd.DataFrame(
        {
            "reading_id": [f"{vehicle_id}-{i:04d}" for i in range(len(xs))],
            "vehicle_id": vehicle_id,
            "route_id": route_id,
            "direction_id": direction_id,
            "captured_at": START + pd.to_timedelta(seconds, unit="s"),
            "x": np.asarray(xs, dtype=float),
            "y": ys,
        }
    )


def _build(readings: pd.DataFrame, run_id: str = RUN) -> trips.TripsResult:
    return trips.build_trips(
        progress.locate_readings(readings, ROUTES), ROUTES, run_id
    )


def _numbers(result: trips.TripsResult) -> list[int | None]:
    """Trip of each reading, numbered in the order of the trips table."""
    number = {trip: i for i, trip in enumerate(result.trips["trip_id"])}
    return [number.get(trip) for trip in result.readings["trip_id"]]


def _reasons(result: trips.TripsResult) -> list[str]:
    return result.trips["start_reason"].tolist()


def test_a_bus_that_goes_forward_makes_one_trip():
    result = _build(_at([100, 400, 400, 900]))

    assert _numbers(result) == [0, 0, 0, 0]
    assert result.trips.to_dict("records") == [
        {
            "trip_id": "run-1:v1-0000",
            "vehicle_id": "v1",
            "route_id": "A",
            "direction_id": 0,
            "started_at": START,
            "ended_at": START + pd.Timedelta(seconds=135),
            "from_m": 100,
            "to_m": 900,
            "reading_count": 4,
            "is_complete": False,
            "start_reason": trips.FIRST_READING,
            "is_direction_corrected": False,
        }
    ]
    assert result.jumps.empty


def test_trip_with_a_corrected_reading_says_so():
    # The API reported direction 1 until the third reading.
    readings = progress.locate_readings(_at([100, 400, 700, 900]), ROUTES)
    readings["reported_direction_id"] = [1, 1, 0, 0]
    other = _at([100, 400], vehicle_id="v2")
    readings = pd.concat(
        [
            readings,
            progress.locate_readings(other, ROUTES).assign(
                reported_direction_id=0
            ),
        ],
        ignore_index=True,
    )

    result = trips.build_trips(readings, ROUTES, RUN)

    assert result.trips["is_direction_corrected"].tolist() == [True, False]


def test_jump_that_returns_loses_only_the_reading_in_the_middle():
    result = _build(_at([100, 200, 5000, 300, 400]))

    assert _numbers(result) == [0, 0, None, 0, 0]
    assert result.readings["is_undone_jump"].tolist() == [
        False,
        False,
        True,
        False,
        False,
    ]
    assert result.trips["reading_count"].tolist() == [4]
    assert result.trips["to_m"].tolist() == [400]
    assert result.jumps.to_dict("records") == [
        {
            "vehicle_id": "v1",
            "before_reading_id": "v1-0001",
            "after_reading_id": "v1-0002",
            "before_captured_at": START + pd.Timedelta(seconds=45),
            "after_captured_at": START + pd.Timedelta(seconds=90),
            "distance_m": 4800,
            "speed_kmh": pytest.approx(384),
            "action": trips.QUARANTINE,
        }
    ]


def test_jump_that_stays_starts_a_trip():
    result = _build(_at([100, 200, 5000, 5100]))

    assert _numbers(result) == [0, 0, 1, 1]
    assert _reasons(result) == [trips.FIRST_READING, trips.JUMP]
    assert not result.readings["is_undone_jump"].any()
    assert result.jumps["action"].tolist() == [trips.NEW_TRIP]
    assert result.jumps["after_reading_id"].tolist() == ["v1-0002"]


def test_jump_at_the_last_reading_stays():
    result = _build(_at([100, 200, 5000]))

    assert _numbers(result) == [0, 0, 1]
    assert result.jumps["action"].tolist() == [trips.NEW_TRIP]


@pytest.mark.parametrize(
    "change",
    [{"route_id": ["A", "A", "B", "B"]}, {"direction_id": [0, 0, 1, 1]}],
)
def test_change_of_route_or_direction_starts_a_trip(change: dict):
    result = _build(_at([5000, 5100, 5000, 5100], **change))

    assert _numbers(result) == [0, 0, 1, 1]
    assert _reasons(result) == [trips.FIRST_READING, trips.ROUTE_CHANGE]
    assert result.jumps.empty


def test_jump_to_another_route_is_in_the_jumps_and_is_a_route_change():
    result = _build(_at([100, 200, 5000, 5100], route_id=["A", "A", "B", "B"]))

    assert _reasons(result) == [trips.FIRST_READING, trips.ROUTE_CHANGE]
    assert result.jumps["action"].tolist() == [trips.NEW_TRIP]


def test_vehicle_that_alternates_nearby_makes_a_trip_per_reading():
    result = _build(_at([100, 200, 300, 400], route_id=["A", "B", "A", "B"]))

    assert _numbers(result) == [0, 1, 2, 3]
    assert result.trips["route_id"].tolist() == ["A", "B", "A", "B"]


def test_vehicle_that_alternates_far_away_keeps_only_one_route():
    # As 3117: each reading of the other route is a jump that returns.
    result = _build(
        _at([100, 5000, 200, 5100, 300], route_id=["A", "B", "A", "B", "A"])
    )

    assert _numbers(result) == [0, None, 0, None, 0]
    assert result.jumps["action"].tolist() == [trips.QUARANTINE] * 2


@pytest.mark.parametrize(
    ("gap_s", "expected"),
    [(settings.TRIP_MAX_GAP_S, [0, 0, 0]), (301, [0, 0, 1])],
)
def test_gap_in_the_middle_starts_a_trip(gap_s: int, expected: list[int]):
    result = _build(_at([100, 400, 900], seconds=[0, 45, 45 + gap_s]))

    assert _numbers(result) == expected
    assert (trips.GAP in _reasons(result)) == (gap_s > settings.TRIP_MAX_GAP_S)


@pytest.mark.parametrize(
    ("back_to", "expected"), [(1500, [0, 0, 0]), (1499, [0, 0, 1])]
)
def test_moving_back_past_the_limit_starts_a_trip(
    back_to: float, expected: list[int]
):
    result = _build(_at([1000, 2000, back_to]))

    assert _numbers(result) == expected
    assert (trips.BACKWARD in _reasons(result)) == (back_to < 1500)


def test_moving_back_is_counted_from_the_farthest_point_of_the_trip():
    # Never more than 300 m at a time, against the direction.
    result = _build(_at([3000, 2700, 2400, 2100, 1800, 2500, 2100]))

    assert _numbers(result) == [0, 0, 1, 1, 2, 2, 2]
    assert _reasons(result)[1:] == [trips.BACKWARD, trips.BACKWARD]


def test_a_new_lap_starts_a_trip():
    lap = [0, 1000, 3000, 5000, 7000, 9000, 10_000]
    seconds = [i * 240 for i in range(14)]

    result = _build(_at([*lap, *lap], seconds=seconds))

    assert _numbers(result) == [0] * 7 + [1] * 7
    assert result.trips["is_complete"].tolist() == [True, True]


def test_off_route_reading_neither_breaks_nor_joins_a_trip():
    result = _build(_at([100, 5000, 200], ys=[0, 4000, 0]))

    assert _numbers(result) == [0, None, 0]
    assert not result.readings["is_undone_jump"].any()
    assert result.jumps.empty


def test_off_route_first_reading_is_not_the_start():
    result = _build(_at([100, 200], ys=[400, 0]))

    assert _numbers(result) == [None, 0]
    assert _reasons(result) == [trips.FIRST_READING]


def test_excluded_route_has_no_trip_and_ends_the_one_before():
    result = _build(
        _at([100, 200, 300, 400, 500], route_id=["A", "A", "C", "A", "A"])
    )

    assert _numbers(result) == [0, 0, None, 1, 1]
    assert _reasons(result) == [trips.FIRST_READING, trips.ROUTE_CHANGE]


def test_jump_to_an_excluded_route_starts_no_trip():
    result = _build(
        _at([100, 200, 5000, 5100, 5200], route_id=["A", "A", "C", "C", "A"])
    )

    assert _numbers(result) == [0, 0, None, None, 1]
    assert result.jumps["action"].tolist() == [trips.NO_TRIP]


def test_readings_at_the_same_time_are_not_in_the_same_trip():
    result = _build(_at([100, 200, 300], seconds=[0, 0, 45]))

    assert _numbers(result) == [0, 1, 1]
    assert _reasons(result) == [trips.FIRST_READING, trips.SAME_TIME]
    assert result.trips["trip_id"].is_unique


@pytest.mark.parametrize(
    ("route_id", "xs", "expected"),
    [
        ("A", [500, 5000, 9500], True),
        ("A", [501, 5000, 9500], False),
        ("A", [500, 5000, 9499], False),
        # On a short shape, 500 m at each end would accept anything.
        ("short", [100, 500, 900], True),
        ("short", [101, 500, 900], False),
        ("short", [490, 510], False),
    ],
)
def test_complete_trip_gets_near_both_ends(
    route_id: str, xs: list[float], expected: bool
):
    seconds = [240 * i for i in range(len(xs))]

    result = _build(_at(xs, route_id=route_id, seconds=seconds))

    assert result.trips["is_complete"].tolist() == [expected]


def test_vehicles_do_not_share_trips():
    readings = pd.concat([_at([100, 200]), _at([300, 400], vehicle_id="v2")])

    result = _build(readings)

    assert _numbers(result) == [0, 0, 1, 1]
    assert result.trips["vehicle_id"].tolist() == ["v1", "v2"]


def test_trip_id_depends_on_the_run_and_not_on_the_other_vehicles():
    one = _at([100, 200, 5000, 5100], vehicle_id="v2")
    both = pd.concat([_at([100, 400]), one], ignore_index=True)

    alone = _build(one).trips["trip_id"]
    together = _build(both).trips["trip_id"]
    other_run = _build(one, "run-2").trips["trip_id"]

    assert together.tolist()[1:] == alone.tolist()
    assert not set(alone) & set(other_run)


def test_keeps_rows_order_index_and_input():
    readings = _at([100, 400, 700]).iloc[[2, 0, 1]]
    readings.index = [7, 7, 3]
    located = progress.locate_readings(readings, ROUTES)
    before = located.copy()

    result = trips.build_trips(located, ROUTES, RUN).readings

    pd.testing.assert_frame_equal(located, before)
    pd.testing.assert_frame_equal(result[before.columns], before)
    assert result["trip_id"].nunique() == 1


def test_tables_without_rows_keep_the_column_types():
    full = _build(_at([100, 200, 5000, 5100]))

    empty = _build(_at([100]).iloc[:0])
    no_trips = _build(_at([100, 200], route_id="C"))

    for result in (empty, no_trips):
        assert result.trips.empty
        assert result.jumps.empty
        assert result.trips.dtypes.equals(full.trips.dtypes)
        assert result.jumps.dtypes.equals(full.jumps.dtypes)
        assert result.readings.dtypes["trip_id"] == "str"


@hypothesis.strategies.composite
def _any_readings(draw: hypothesis.strategies.DrawFn) -> pd.DataFrame:
    """Readings of two vehicles, in any order, some at the same time."""
    row = hypothesis.strategies.tuples(
        hypothesis.strategies.sampled_from(["v1", "v2"]),
        hypothesis.strategies.sampled_from(
            [("A", 0), ("A", 0), ("A", 0), ("A", 1), ("B", 0), ("C", 0)]
        ),
        hypothesis.strategies.integers(0, 1500),
        hypothesis.strategies.one_of(
            hypothesis.strategies.floats(0, 3000),
            hypothesis.strategies.floats(0, LENGTH_M),
        ),
        hypothesis.strategies.sampled_from([0.0, 0.0, 0.0, 49.0, 400.0]),
    )
    rows = draw(hypothesis.strategies.lists(row, min_size=1, max_size=30))
    return pd.DataFrame(
        {
            "reading_id": [f"r{i:03d}" for i in range(len(rows))],
            "vehicle_id": [vehicle for vehicle, *_ in rows],
            "route_id": [route[0] for _, route, *_ in rows],
            "direction_id": [route[1] for _, route, *_ in rows],
            "captured_at": START
            + pd.to_timedelta([row[2] for row in rows], unit="s"),
            "x": [row[3] for row in rows],
            "y": [row[4] for row in rows],
        }
    )


@hypothesis.given(readings=_any_readings())
def test_time_grows_and_no_trip_moves_back_past_the_limit(
    readings: pd.DataFrame,
):
    result = _build(readings)

    in_trips = result.readings.dropna(subset="trip_id").sort_values(
        ["trip_id", "captured_at"]
    )
    by_trip = in_trips.groupby("trip_id")
    elapsed_s = by_trip["captured_at"].diff().dt.total_seconds().dropna()
    assert (elapsed_s > 0).all()
    assert (elapsed_s <= settings.TRIP_MAX_GAP_S).all()
    behind = by_trip["distance_along_m"].cummax() - in_trips["distance_along_m"]
    assert (behind <= settings.TRIP_MAX_BACKWARD_M).all()
    moved = np.hypot(by_trip["x"].diff(), by_trip["y"].diff())[elapsed_s.index]
    assert not progress.is_jump(moved.to_numpy(), elapsed_s.to_numpy()).any()
    same = by_trip[["vehicle_id", "route_id", "direction_id"]].nunique()
    assert (same == 1).all(axis=None)


@hypothesis.given(readings=_any_readings())
def test_every_reading_is_in_a_trip_unless_there_is_a_reason(
    readings: pd.DataFrame,
):
    result = _build(readings)

    located = result.readings
    left_out = (
        located["is_undone_jump"]
        | located["distance_along_m"].isna()
        | (located["distance_from_shape_m"] > settings.OFF_ROUTE_M)
    )
    assert (located["trip_id"].isna() == left_out).all()
    assert result.trips["trip_id"].is_unique
    counts = located["trip_id"].value_counts()
    assert (
        result.trips.set_index("trip_id")["reading_count"].to_dict()
        == counts.to_dict()
    )
    undone = result.jumps["action"] == trips.QUARANTINE
    assert sorted(result.jumps["after_reading_id"][undone]) == sorted(
        located["reading_id"][located["is_undone_jump"]]
    )


@hypothesis.given(
    readings=_any_readings(), seed=hypothesis.strategies.integers(0, 2**32 - 1)
)
def test_order_of_the_input_does_not_change_the_result(
    readings: pd.DataFrame, seed: int
):
    result = _build(readings)
    shuffled = _build(readings.sample(frac=1, random_state=seed))

    pd.testing.assert_frame_equal(
        shuffled.readings.sort_index(), result.readings
    )
    pd.testing.assert_frame_equal(shuffled.trips, result.trips)
    pd.testing.assert_frame_equal(shuffled.jumps, result.jumps)
