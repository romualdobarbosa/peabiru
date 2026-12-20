"""Tests for the correction of the direction the API reports wrong."""

from collections.abc import Sequence
import itertools

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import shapely

from peabiru.silver import direction
from peabiru.silver import progress
from peabiru.silver import settings

START = pd.Timestamp("2026-12-18T16:00:00Z")
LENGTH_M = 10_000
# The bump of route "D" direction 0: from 4000 to 4400 m it goes around a
# block, 80 m away from the street of direction 1.
BUMP_Y = 80
SHAPES = {
    # Both directions on the same street, as most routes in the center.
    ("A", 0): [(0, 0), (LENGTH_M, 0)],
    ("A", 1): [(LENGTH_M, 0), (0, 0)],
    # Only one direction.
    ("B", 0): [(0, 0), (LENGTH_M, 0)],
    # A route cut in two (ADR 0017): the return is 30 m away and 1 km
    # longer.
    ("L", 0): [(0, 0), (5000, 0)],
    ("L", 1): [(6000, 30), (0, 30)],
    ("D", 0): [
        (0, 0),
        (4000, 0),
        (4000, BUMP_Y),
        (4400, BUMP_Y),
        (4400, 0),
        (LENGTH_M, 0),
    ],
    ("D", 1): [(LENGTH_M, 0), (0, 0)],
}
ROUTES = gpd.GeoDataFrame(
    {
        "route_id": [route for route, _ in SHAPES],
        "direction_id": [direction for _, direction in SHAPES],
        "shape_id": "s",
        "length_m": [shapely.LineString(c).length for c in SHAPES.values()],
    },
    geometry=[shapely.LineString(coords) for coords in SHAPES.values()],
    crs="EPSG:31983",
)


def _at(
    xs: Sequence[float],
    *,
    direction_id: int | Sequence[int] = 0,
    route_id: str = "A",
    step_s: float = 45,
    vehicle_id: str = "v1",
) -> pd.DataFrame:
    """Readings of one vehicle on the street y = 0, ``step_s`` apart."""
    return pd.DataFrame(
        {
            "reading_id": [f"{vehicle_id}-{i:04d}" for i in range(len(xs))],
            "vehicle_id": vehicle_id,
            "route_id": route_id,
            "direction_id": direction_id,
            "captured_at": START
            + pd.to_timedelta(np.arange(len(xs)) * step_s, unit="s"),
            "x": np.asarray(xs, dtype=float),
            "y": 0.0,
        }
    )


def _run(*xs: float, step: float = 250) -> list[float]:
    """Positions from the first to the last of each pair, ``step`` apart."""
    points: list[float] = []
    for start, end in itertools.pairwise(xs):
        count = round(abs(end - start) / step)
        points.extend(np.linspace(start, end, count + 1)[:-1].tolist())
    return [*points, xs[-1]]


def _correct(readings: pd.DataFrame) -> direction.DirectionResult:
    return direction.correct_directions(
        progress.locate_readings(readings, ROUTES), ROUTES
    )


def _directions(result: direction.DirectionResult) -> list[int]:
    return result.readings["direction_id"].tolist()


def test_wrong_direction_until_the_terminal_is_corrected():
    # Reports direction 0, drives direction 1 to its end at x = 0, waits
    # there and only then drives direction 0.
    going_back = _run(5000, 0)
    readings = _at([*going_back, 0, 0, 0, *_run(0, 3000)[1:]])

    result = _correct(readings)

    wrong = len(going_back)
    assert _directions(result)[:wrong] == [1] * wrong
    assert _directions(result)[-12:] == [0] * 12
    assert result.readings["reported_direction_id"].eq(0).all()
    assert result.readings["distance_along_m"].iloc[:wrong].tolist() == (
        pytest.approx([LENGTH_M - x for x in going_back])
    )
    assert result.stretches == 1


def test_wrong_direction_from_the_terminal_is_corrected():
    # Reports direction 1 and drives it to x = 0, then turns and drives
    # direction 0 without the API changing.
    right = _run(3000, 0)
    readings = _at([*right, *_run(0, 5000)[1:]], direction_id=1)

    result = _correct(readings)

    assert _directions(result)[: len(right) - 1] == [1] * (len(right) - 1)
    assert _directions(result)[-19:] == [0] * 19


def test_whole_stretch_in_the_wrong_direction_is_corrected():
    readings = _at(_run(1000, 9000), direction_id=1)

    result = _correct(readings)

    assert _directions(result) == [0] * len(readings)
    assert result.readings["reported_direction_id"].eq(1).all()
    assert result.readings["distance_along_m"].tolist() == pytest.approx(
        readings["x"].tolist()
    )


def test_return_in_the_middle_of_the_route_is_corrected():
    # Drives direction 0 to the middle, waits and comes back.
    out = _run(1000, 5000)
    readings = _at([*out, *[5000] * 5, *_run(5000, 1000)[1:]])

    result = _correct(readings)

    assert _directions(result)[: len(out)] == [0] * len(out)
    assert _directions(result)[-15:] == [1] * 15


@pytest.mark.parametrize(
    "xs",
    [
        # There and back on the same street, the API right both ways.
        _run(0, LENGTH_M) + _run(LENGTH_M, 0)[1:],
        # Maneuver at the terminal: back and forth by a few tens of meters.
        [*_run(8000, 9900), 9950, 9920, 9980, 9940, 9990, 9960, 10_000],
        # Parked.
        [5000] * 30,
        # A short step back.
        _run(1000, 3000) + _run(3000, 2200)[1:] + _run(2200, 5000)[1:],
    ],
    ids=["there_and_back", "maneuver", "parked", "short_step_back"],
)
def test_what_is_not_a_wrong_direction_stays(xs):
    there = len(_run(0, LENGTH_M))
    reported = [0] * len(xs)
    if len(xs) > there and xs[there] < xs[there - 1]:
        reported[there:] = [1] * (len(xs) - there)
    readings = _at(xs, direction_id=reported)

    result = _correct(readings)

    assert _directions(result) == reported
    assert result.stretches == 0
    pd.testing.assert_series_equal(
        result.readings["distance_along_m"],
        progress.locate_readings(readings, ROUTES)["distance_along_m"],
    )


@pytest.mark.parametrize(
    ("count", "corrected"),
    [(settings.DIRECTION_FIX_MIN_READINGS - 1, False), (4, True)],
)
def test_needs_enough_readings(count, corrected):
    # 1 km every 90 s, 40 km/h.
    readings = _at([6000 - 1000 * i for i in range(count)], step_s=90)

    result = _correct(readings)

    assert _directions(result) == [int(corrected)] * count


@pytest.mark.parametrize(
    ("advance_m", "corrected"),
    [
        (1400, False),
        (settings.DIRECTION_FIX_MIN_ADVANCE_M + 100, True),
    ],
)
def test_needs_a_minimum_advance(advance_m, corrected):
    readings = _at(np.linspace(5000, 5000 - advance_m, 9).tolist())

    result = _correct(readings)

    assert _directions(result) == [int(corrected)] * 9


def test_too_fast_is_not_corrected():
    # 1 km every 45 s, 80 km/h: possible, but not for a bus on average.
    readings = _at([6000, 5000, 4000, 3000, 2000])

    assert _directions(_correct(readings)) == [0] * 5


def test_a_switch_of_the_api_starts_another_stretch():
    # The API switches to 1 at x = 3000, but the bus keeps going forward:
    # only what comes after the switch is wrong.
    first = _run(1000, 3000)
    readings = _at(
        [*first, *_run(3000, 6000)[1:]],
        direction_id=[0] * len(first) + [1] * 12,
    )

    result = _correct(readings)

    assert _directions(result) == [0] * len(readings)
    assert result.readings["reported_direction_id"].tolist() == (
        [0] * len(first) + [1] * 12
    )


def test_cut_route_uses_the_other_half_measured_on_its_shape():
    # The bus is on the return, 30 m away, and the API snaps it to the way
    # out. The return is 6 km long, so mirroring would be wrong.
    readings = _at(_run(4500, 500), route_id="L")

    result = _correct(readings)

    assert _directions(result) == [1] * len(readings)
    assert result.readings["distance_along_m"].tolist() == pytest.approx(
        [6000 - x for x in readings["x"]]
    )
    assert result.readings["distance_from_shape_m"].tolist() == (
        pytest.approx([30] * len(readings))
    )


def test_route_without_the_other_direction_stays():
    readings = _at(_run(9000, 1000), route_id="B")

    result = _correct(readings)

    assert _directions(result) == [0] * len(readings)
    assert result.stretches == 0


def test_corrected_reading_far_from_the_right_shape_keeps_its_distance():
    # Direction 0 goes around a block that direction 1 does not.
    xs = _run(3000, 6000)
    readings = _at(xs, route_id="D", direction_id=1)

    result = _correct(readings)

    assert _directions(result) == [0] * len(xs)
    away = result.readings["distance_from_shape_m"]
    in_bump = (readings["x"] > 4000) & (readings["x"] < 4400)
    assert in_bump.sum() == 1
    assert (away[in_bump] > settings.OFF_ROUTE_M).all()
    assert (away[~in_bump] == 0).all()


def test_gap_and_jump_end_a_stretch():
    # Two runs back of 1 km each: alone, neither has enough advance.
    for seconds in (settings.TRIP_MAX_GAP_S + 1, 10):
        first = _at(_run(6000, 5000, step=200))
        second = _at(_run(5000, 4000, step=200)[1:])
        second["captured_at"] += first["captured_at"].iloc[-1] - START
        second["captured_at"] += pd.Timedelta(seconds=seconds)
        if seconds == 10:  # a jump of 3 km that stays
            second["x"] -= 3000
        second["reading_id"] = second["reading_id"].str.replace("v1", "v1b")
        readings = pd.concat([first, second], ignore_index=True)

        assert _directions(_correct(readings)) == [0] * len(readings)


def test_vehicles_and_order_do_not_matter():
    wrong = _at(_run(1000, 9000), direction_id=1, vehicle_id="w")
    right = _at(_run(1000, 9000), vehicle_id="r")
    readings = pd.concat([right, wrong], ignore_index=True)
    shuffled = readings.sample(frac=1, random_state=3)

    result = _correct(readings).readings
    again = _correct(shuffled).readings

    pd.testing.assert_frame_equal(again.loc[readings.index], result)
    corrected = result["direction_id"] != result["reported_direction_id"]
    assert result.loc[corrected, "vehicle_id"].unique().tolist() == ["w"]
    assert corrected.sum() == len(wrong)


def test_readings_without_a_stretch_keep_the_reported_direction():
    # Off route, on a route that the split left out, and alone.
    readings = pd.concat(
        [
            _at(_run(1000, 9000), direction_id=1),
            _at([500], vehicle_id="v2", route_id="excluded"),
            _at([500], vehicle_id="v3", direction_id=1),
        ],
        ignore_index=True,
    )
    readings.loc[3, "y"] = 400

    result = _correct(readings).readings

    assert result["direction_id"].iloc[3] == 1
    assert result["direction_id"].iloc[-2:].tolist() == [0, 1]
    assert result["distance_along_m"].iloc[-2:].isna().tolist() == [
        True,
        False,
    ]
