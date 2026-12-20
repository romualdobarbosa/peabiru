"""Tests for the distance along route of each reading."""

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

CRS = "EPSG:31983"
START = pd.Timestamp("2026-12-18T16:00:00Z")
Coords = Sequence[tuple[float, float]]

# 1 km to the end of a street and back along it. The places at 300 m and at
# 1700 m are the same.
SAME_STREET: Coords = [(0, 0), (1000, 0), (0, 0)]
# Enters a 1 km side street, comes back on the lane 20 m away and goes on.
# The side street goes from 1000 to 2000 m and comes back from 2020 to 3020.
SIDE_STREET: Coords = [
    (0, 0),
    (1000, 0),
    (1000, 1000),
    (1020, 1000),
    (1020, 0),
    (3000, 0),
]
# Once around a block, starting and ending at the same corner.
LOOP: Coords = [(0, 0), (1000, 0), (1000, 1000), (0, 1000), (0, 0)]
STRAIGHT: Coords = [(0, 0), (10_000, 0)]


def _route_directions(
    shapes: dict[tuple[str, int], Coords],
) -> gpd.GeoDataFrame:
    lines = [shapely.LineString(coords) for coords in shapes.values()]
    return gpd.GeoDataFrame(
        {
            "route_id": [route for route, _ in shapes],
            "direction_id": [direction for _, direction in shapes],
            "shape_id": "s",
            "length_m": [line.length for line in lines],
        },
        geometry=lines,
        crs=CRS,
    )


def _at(
    points: Sequence[tuple[float, float]],
    *,
    seconds: Sequence[float] | None = None,
    route_id: str | Sequence[str] = "A",
    direction_id: int | Sequence[int] = 0,
    vehicle_id: str = "v1",
) -> pd.DataFrame:
    """Readings of one vehicle at the given positions, 45 s apart."""
    if seconds is None:
        seconds = [45 * i for i in range(len(points))]
    return pd.DataFrame(
        {
            "reading_id": [f"{vehicle_id}-{i:04d}" for i in range(len(points))],
            "vehicle_id": vehicle_id,
            "route_id": route_id,
            "direction_id": direction_id,
            "captured_at": START + pd.to_timedelta(seconds, unit="s"),
            "x": [float(x) for x, _ in points],
            "y": [float(y) for _, y in points],
        }
    )


def _along(
    coords: Coords, points: Sequence[tuple[float, float]], **kwargs
) -> list[float]:
    """Distances along a single shape, rounded to the millimeter."""
    result = progress.locate_readings(
        _at(points, **kwargs), _route_directions({("A", 0): coords})
    )
    return result["distance_along_m"].round(3).tolist()


def _street(*xs: float) -> list[tuple[float, float]]:
    return [(x, 0) for x in xs]


def test_reading_gets_its_distance_along_and_from_the_shape():
    result = progress.locate_readings(
        _at([(100, 0), (400, 30)]), _route_directions({("A", 0): STRAIGHT})
    )

    assert result["distance_along_m"].tolist() == [100, 400]
    assert result["distance_from_shape_m"].tolist() == [0, 30]
    assert result["distance_along_m"].dtype == "float64"
    assert result["distance_from_shape_m"].dtype == "float64"


def test_goes_forward_out_and_back_along_the_same_street():
    points = _street(100, 400, 700, 950, 800, 500, 200)

    assert _along(SAME_STREET, points) == [
        100,
        400,
        700,
        950,
        1200,
        1500,
        1800,
    ]


def test_first_reading_is_settled_by_the_next_ones():
    # Nothing comes before, but only the return leaves through x = 0.
    assert _along(SAME_STREET, _street(800, 500, 200)) == [1200, 1500, 1800]


def test_reading_on_the_wrong_lane_goes_to_the_lane_the_bus_is_on():
    # On the way back, SPTrans puts the bus on the lane it came by. Read as
    # reported, it would go back 600 m and then leap 2 km.
    points = [(1000, 500), (1020, 900), (1000, 600), (1000, 300), (1500, 0)]

    assert _along(SIDE_STREET, points) == [1500, 2120, 2420, 2720, 3500]


def test_the_distance_from_the_shape_is_the_one_to_its_nearest_place():
    result = progress.locate_readings(
        _at([(1020, 900), (1000, 600), (1500, 0)]),
        _route_directions({("A", 0): SIDE_STREET}),
    )

    assert result["distance_along_m"].tolist() == [2120, 2420, 3500]
    assert result["distance_from_shape_m"].tolist() == [0, 0, 0]


def test_nearest_lane_wins_when_both_go_forward():
    # Waiting at the start of the side street: both lanes lead to the exit.
    points = [(1000, 30), (1000, 30), (1500, 0)]

    along = _along(SIDE_STREET, points, seconds=[0, 45, 165])

    assert along == [1030, 1030, 3500]


def test_small_step_back_stays_on_the_same_pass():
    points = _street(300, 500, 490, 500, 485, 600, 900)

    assert _along(SAME_STREET, points) == [300, 500, 490, 500, 485, 600, 900]


def test_far_place_ahead_is_out_of_reach():
    # The return passes by x = 500 at 5500 m. Going back 100 m is likelier
    # than getting there in 45 s.
    coords = [(0, 0), (3000, 0), (0, 0)]

    along = _along(coords, _street(400, 500, 600, 500))

    assert along == [400, 500, 600, 500]


def test_new_lap_starts_over():
    laps = [(500, 0), (1000, 500), (500, 1000), (0, 300), (200, 0), (700, 0)]

    assert _along(LOOP, laps) == [500, 1500, 2500, 3700, 200, 700]


def test_new_lap_on_a_street_used_both_ways_starts_over():
    lap = [200, 500, 800, 900, 500, 200]

    along = _along(SAME_STREET, _street(*lap, *lap))

    once = [200, 500, 800, 900, 1500, 1800]
    assert along == [*once, *once]


def test_bus_going_against_the_shape_is_followed():
    points = [(x, 0) for x in range(9000, 1000, -500)]

    assert _along(STRAIGHT, points) == [x for x, _ in points]


@pytest.mark.parametrize(
    ("gap_s", "expected"),
    [
        # Still the same stretch: 700 is behind, so it is the return.
        (settings.TRIP_MAX_GAP_S, 1300),
        # Starts over, with nothing to tell the two places apart.
        (settings.TRIP_MAX_GAP_S + 1, 700),
    ],
)
def test_window_starts_over_after_a_gap(gap_s: float, expected: float):
    along = _along(
        SAME_STREET, _street(500, 900, 700), seconds=[0, 45, 45 + gap_s]
    )

    assert along == [500, 900, expected]


def test_window_starts_over_when_the_direction_or_the_route_changes():
    routes = _route_directions(
        {("A", 0): SAME_STREET, ("A", 1): SAME_STREET, ("B", 0): SAME_STREET}
    )
    for route, direction in (("A", 1), ("B", 0)):
        readings = _at(
            _street(500, 900, 700),
            route_id=["A", "A", route],
            direction_id=[0, 0, direction],
        )

        result = progress.locate_readings(readings, routes)

        assert result["distance_along_m"].tolist() == [500, 900, 700]


def test_window_starts_over_after_a_jump_that_stays():
    # 3 km on, down the same street and back, 9 km from the jump.
    coords = [(0, 0), (9000, 0), (10_000, 0), (9000, 0)]
    points = _street(500, 900, 9500, 9600)

    assert _along(coords, points) == [500, 900, 9500, 9600]


def test_jump_that_returns_does_not_disturb_the_next_reading():
    # The return passes by x = 700 at 12_300. The jump to x = 5000 in the
    # middle would make it the nearest place ahead.
    coords = [(0, 0), (6500, 0), (0, 0)]
    points = _street(500, 600, 5000, 700, 800)

    assert _along(coords, points) == [500, 600, 5000, 700, 800]


def test_off_route_reading_does_not_disturb_the_next_one():
    points = [(500, 0), (900, 0), (900, 400), (700, 0)]

    result = progress.locate_readings(
        _at(points), _route_directions({("A", 0): SAME_STREET})
    )

    assert result["distance_along_m"].tolist() == [500, 900, 900, 1300]
    assert result["distance_from_shape_m"].tolist() == [0, 0, 400, 0]


def test_reading_without_route_direction_gets_no_distance():
    readings = _at(
        _street(100, 200, 300, 400),
        route_id=["A", "excluded", "A", "A"],
        direction_id=[0, 0, 1, 0],
    )

    result = progress.locate_readings(
        readings, _route_directions({("A", 0): STRAIGHT})
    )

    columns = ["distance_along_m", "distance_from_shape_m"]
    assert result[columns].isna().all(axis=1).tolist() == [
        False,
        True,
        True,
        False,
    ]
    assert result["distance_along_m"].iloc[[0, 3]].tolist() == [100, 400]


@pytest.mark.parametrize("value", [np.nan, np.inf])
def test_reading_without_position_gets_no_distance(value: float):
    points = [(500, 0), (value, value), (900, 0), (700, 0)]

    result = progress.locate_readings(
        _at(points), _route_directions({("A", 0): SAME_STREET})
    )

    assert result["distance_along_m"].isna().tolist() == [
        False,
        True,
        False,
        False,
    ]


def test_vehicles_do_not_disturb_each_other():
    out = _at(_street(500, 700, 900), vehicle_id="v1")
    back = _at(_street(0, 300, 200), vehicle_id="v2", seconds=[0, 50, 95])
    routes = _route_directions({("A", 0): SAME_STREET})

    both = progress.locate_readings(pd.concat([out, back]), routes)

    alone = [progress.locate_readings(r, routes) for r in (out, back)]
    pd.testing.assert_frame_equal(both, pd.concat(alone))


def test_keeps_rows_order_index_and_input():
    readings = _at(_street(100, 400, 700)).iloc[[2, 0, 1]]
    readings.index = [7, 7, 3]
    before = readings.copy()

    result = progress.locate_readings(
        readings, _route_directions({("A", 0): STRAIGHT})
    )

    pd.testing.assert_frame_equal(readings, before)
    pd.testing.assert_frame_equal(result[before.columns], before)
    assert result["distance_along_m"].tolist() == pytest.approx([700, 100, 400])


def test_no_readings_gives_the_same_columns():
    result = progress.locate_readings(
        _at([]), _route_directions({("A", 0): STRAIGHT})
    )

    assert result.empty
    assert result["distance_along_m"].dtype == "float64"
    assert result["distance_from_shape_m"].dtype == "float64"


def test_jump_needs_both_the_distance_and_the_speed():
    # 2 km in 60 s is exactly 120 km/h.
    distance_m = np.array([2000, 1999, 2000, 50_000, 2000])
    elapsed_s = np.array([60, 10, 61, 3600, 0])

    assert progress.is_jump(distance_m, elapsed_s).tolist() == [
        True,
        False,
        False,
        False,
        True,
    ]


def _links(points: Sequence[tuple[float, float]], **kwargs) -> pd.DataFrame:
    readings = progress.locate_readings(
        _at(points, **kwargs), _route_directions({("A", 0): STRAIGHT})
    )
    return progress.link_readings(readings)


def test_link_skips_a_jump_that_returns():
    links = _links(_street(100, 200, 5000, 300, 400))

    assert links["previous"].tolist() == [-1, 0, 1, 1, 3]
    assert links["is_undone_jump"].tolist() == [
        False,
        False,
        True,
        False,
        False,
    ]


def test_link_keeps_a_jump_that_stays():
    links = _links(_street(100, 200, 5000, 5100))

    assert links["previous"].tolist() == [-1, 0, 1, 2]
    assert not links["is_undone_jump"].any()


def test_link_of_a_vehicle_that_alternates_undoes_only_one_side():
    links = _links(_street(100, 5000, 100, 5000, 100))

    assert links["previous"].tolist() == [-1, 0, 0, 2, 2]
    assert links["is_undone_jump"].tolist() == [
        False,
        True,
        False,
        True,
        False,
    ]


def test_link_leaves_off_route_readings_out():
    links = _links([(100, 0), (5000, 4000), (200, 0)])

    assert links["previous"].tolist() == [-1, -1, 0]
    assert not links["is_undone_jump"].any()


SHAPES = {
    ("A", 0): SAME_STREET,
    ("A", 1): SIDE_STREET,
    ("B", 0): LOOP,
    ("B", 1): [(0, 0), (4000, 0), (4000, 10), (0, 10), (0, 0), (0, 0)],
}


@hypothesis.strategies.composite
def _any_readings(draw: hypothesis.strategies.DrawFn) -> pd.DataFrame:
    """Readings of a few vehicles on and around the shapes, in any order."""
    coordinate = hypothesis.strategies.one_of(
        hypothesis.strategies.sampled_from([0.0, 10.0, 500.0, 1000.0, 1020.0]),
        hypothesis.strategies.floats(-200, 4200),
    )
    row = hypothesis.strategies.tuples(
        hypothesis.strategies.sampled_from(["v1", "v2"]),
        hypothesis.strategies.sampled_from([*SHAPES, ("C", 0)]),
        # Few seconds, so that some readings have the same time.
        hypothesis.strategies.integers(0, 600),
        coordinate,
        coordinate,
    )
    rows = draw(hypothesis.strategies.lists(row, min_size=1, max_size=25))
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
def test_distance_stays_between_zero_and_the_length(readings: pd.DataFrame):
    routes = _route_directions(SHAPES)

    result = progress.locate_readings(readings, routes).merge(
        routes, on=["route_id", "direction_id"]
    )

    assert result["distance_along_m"].between(0, result["length_m"]).all()
    # The place given is never farther than the off-route limit, unless the
    # whole shape is.
    place = shapely.line_interpolate_point(
        result["geometry"].to_numpy(), result["distance_along_m"]
    )
    distance = shapely.distance(place, shapely.points(result[["x", "y"]]))
    limit = result["distance_from_shape_m"].clip(lower=settings.OFF_ROUTE_M)
    assert (distance <= limit + 1e-6).all()


@hypothesis.given(
    readings=_any_readings(), seed=hypothesis.strategies.integers(0, 2**32 - 1)
)
def test_order_of_the_input_does_not_change_the_result(
    readings: pd.DataFrame, seed: int
):
    routes = _route_directions(SHAPES)

    result = progress.locate_readings(readings, routes)
    shuffled = progress.locate_readings(
        readings.sample(frac=1, random_state=seed),
        routes.sample(frac=1, random_state=seed),
    )

    pd.testing.assert_frame_equal(
        shuffled.sort_index(), result, check_exact=True
    )
