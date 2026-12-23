"""Tests for the split point of routes with a single GTFS direction."""

from collections.abc import Sequence

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import shapely

from peabiru.silver import settings
from peabiru.silver import split

CRS = "EPSG:31983"
Coords = Sequence[tuple[float, float]]

# Goes 1 km down a street and comes back along it: the turn is at 1000 m.
SAME_STREET: Coords = [(0, 0), (1000, 0), (0, 0)]
# Same street both ways, with a block to go around at the far end.
AROUND_BLOCK: Coords = [
    (0, 0),
    (1000, 0),
    (1000, 300),
    (1300, 300),
    (1300, 0),
    (0, 0),
]


def _shapes(**coords: Coords) -> gpd.GeoDataFrame:
    """Shapes named ``s_<name>``, as in ``shapes.parquet``."""
    lines = [shapely.LineString(c) for c in coords.values()]
    return gpd.GeoDataFrame(
        {
            "shape_id": [f"s_{name}" for name in coords],
            "length_m": [line.length for line in lines],
        },
        geometry=lines,
        crs=CRS,
    )


def _route_directions(
    *rows: tuple[str, int, str | None],
) -> pd.DataFrame:
    table = pd.DataFrame(rows, columns=["route_id", "direction_id", "shape_id"])
    return table.assign(headsign="Centro")


def _readings(
    coords: Coords,
    outbound: Sequence[float],
    inbound: Sequence[float],
    *,
    route_id: str = "A",
) -> pd.DataFrame:
    """Readings at the given distances along the whole round trip."""
    along = np.array([*outbound, *inbound], dtype=float)
    points = shapely.line_interpolate_point(shapely.LineString(coords), along)
    return pd.DataFrame(
        {
            "route_id": route_id,
            "direction_id": np.repeat([0, 1], [len(outbound), len(inbound)]),
            "vehicle_id": "moving",
            "captured_at": pd.Timestamp("2026-12-21T20:00Z")
            + pd.to_timedelta(np.arange(len(along)) * 45, unit="s"),
            "x": shapely.get_x(points),
            "y": shapely.get_y(points),
        }
    )


def _stops(
    coords: Coords,
    along: Sequence[float],
    *,
    route_id: str = "A",
    direction_id: int = 0,
) -> gpd.GeoDataFrame:
    line = shapely.LineString(coords)
    return gpd.GeoDataFrame(
        {
            "route_id": route_id,
            "direction_id": direction_id,
            "stop_sequence": range(1, len(along) + 1),
            "stop_id": [f"p{i}" for i in range(len(along))],
            "stop_name": "Stop",
            "distance_along_m": np.array(along, dtype=float),
            "distance_from_shape_m": 0.0,
        },
        geometry=shapely.line_interpolate_point(line, along),
        crs=CRS,
    )


def _split_one(
    coords: Coords,
    readings: pd.DataFrame,
    stops_along: Sequence[float] = (0, 500, 1500),
    *,
    direction_id: int = 0,
) -> split.SplitResult:
    return split.split_routes(
        readings,
        _shapes(a=coords),
        _route_directions(("A", direction_id, "s_a")),
        _stops(coords, stops_along, direction_id=direction_id),
    )


def _only(table: pd.DataFrame) -> pd.Series:
    assert len(table) == 1
    return table.iloc[0]


def test_single_direction_routes_are_the_ones_to_split():
    route_directions = _route_directions(
        ("B", 1, "s_b"), ("A", 0, "s_a"), ("C", 0, "s_a"), ("C", 1, "s_b")
    )
    assert split.single_direction_routes(route_directions) == ["A", "B"]


def test_split_point_is_the_turn_on_a_street_used_both_ways():
    readings = _readings(SAME_STREET, range(0, 1001, 40), range(1000, 2001, 40))
    point = _only(_split_one(SAME_STREET, readings).split_points)
    assert point["split_m"] == pytest.approx(1000)
    assert point["fit"] == 1.0
    assert point.geometry.equals_exact(shapely.Point(1000, 0), 1e-6)
    assert pd.isna(point["excluded_reason"])


def test_split_point_is_where_the_direction_changes_not_the_middle():
    # Direction changes at 1450 m, on the far side of the block. The middle of
    # the shape is at 1600 m.
    readings = _readings(
        AROUND_BLOCK, range(0, 1450, 25), range(1450, 3200, 25)
    )
    point = _only(_split_one(AROUND_BLOCK, readings).split_points)
    assert point["split_m"] == pytest.approx(1450, abs=25)


def test_few_wrong_readings_do_not_move_the_split_point():
    clean = _readings(AROUND_BLOCK, range(0, 1450, 10), range(1450, 3200, 10))
    # Still says direction 0 a little after the turn.
    late = _readings(AROUND_BLOCK, [1600, 1620], [])
    point = _only(
        _split_one(AROUND_BLOCK, pd.concat([clean, late])).split_points
    )
    assert point["split_m"] == pytest.approx(1450, abs=40)
    assert settings.SPLIT_MIN_FIT < point["fit"] < 1


def test_slack_says_how_far_the_split_point_could_move():
    # Nobody was seen between 300 m and 1500 m, so any cut there fits.
    loop: Coords = [(0, 0), (500, 0), (500, 500), (0, 500), (0, 0)]
    readings = _readings(loop, range(0, 301, 10), range(1500, 2001, 10))
    point = _only(_split_one(loop, readings).split_points)
    assert point["split_m"] == pytest.approx(900)
    assert point["slack_m"] == pytest.approx(1200 + 2 * 20)


def test_equally_good_places_apart_do_not_average_into_a_bad_one():
    # One stray reading in each direction: the cut can give up on either,
    # at 800 m or so or at 1200 m or so, but between them it misses both.
    loop: Coords = [(0, 0), (500, 0), (500, 500), (0, 500), (0, 0)]
    readings = _readings(
        loop, [*range(0, 700, 10), 1200], [800, *range(1310, 2010, 10)]
    )
    point = _only(_split_one(loop, readings).split_points)
    outbound = point["split_m"] >= 1180
    inbound = point["split_m"] <= 820
    assert outbound or inbound


def test_halves_add_up_to_the_original_shape():
    readings = _readings(
        AROUND_BLOCK, range(0, 1450, 25), range(1450, 3200, 25)
    )
    result = _split_one(AROUND_BLOCK, readings)
    halves = result.route_directions
    whole = shapely.LineString(AROUND_BLOCK)
    cut = _only(result.split_points).geometry

    assert halves["route_id"].tolist() == ["A", "A"]
    assert halves["direction_id"].tolist() == [0, 1]
    assert halves["shape_id"].tolist() == ["s_a", "s_a"]
    assert halves["length_m"].sum() == pytest.approx(whole.length)
    assert halves["length_m"].tolist() == halves.geometry.length.tolist()
    first, second = halves.geometry
    assert first.coords[0] == whole.coords[0]
    assert first.coords[-1] == cut.coords[0] == second.coords[0]
    assert second.coords[-1] == whole.coords[-1]


def test_the_first_half_is_direction_0_even_if_the_gtfs_only_has_1():
    readings = _readings(SAME_STREET, range(0, 1001, 40), range(1000, 2001, 40))
    result = _split_one(SAME_STREET, readings, direction_id=1)
    first, second = result.route_directions.geometry
    assert result.route_directions["direction_id"].tolist() == [0, 1]
    assert first.coords[0] == (0, 0)
    assert second.coords[0] == pytest.approx((1000, 0))
    assert result.stops["direction_id"].tolist() == [0, 0, 1]


def test_every_stop_goes_to_one_half_counted_from_its_start():
    readings = _readings(SAME_STREET, range(0, 1001, 40), range(1000, 2001, 40))
    result = _split_one(
        SAME_STREET, readings, stops_along=[0, 400, 1100, 1600, 2000]
    )
    stops = result.stops
    assert stops["stop_id"].tolist() == ["p0", "p1", "p2", "p3", "p4"]
    assert stops["stop_sequence"].tolist() == [1, 2, 3, 4, 5]
    assert stops["direction_id"].tolist() == [0, 0, 1, 1, 1]
    assert stops["distance_along_m"].tolist() == pytest.approx(
        [0, 400, 100, 600, 1000]
    )
    lines = result.route_directions.set_index("direction_id").geometry
    on_half = shapely.line_interpolate_point(
        lines.loc[stops["direction_id"]].to_numpy(),
        stops["distance_along_m"].to_numpy(),
    )
    assert shapely.distance(on_half, stops.geometry.to_numpy()).max() < 1e-6


def test_stop_exactly_at_the_split_point_ends_the_first_half():
    readings = _readings(SAME_STREET, range(0, 1001, 40), range(1000, 2001, 40))
    split_m = _only(_split_one(SAME_STREET, readings).split_points)["split_m"]
    stop = _only(_split_one(SAME_STREET, readings, [split_m]).stops)
    assert stop["direction_id"] == 0
    assert stop["distance_along_m"] == split_m


@pytest.mark.parametrize(
    ("outbound", "inbound", "reason"),
    [
        (20, 20, None),
        (19, 200, "too_few_readings"),
        (200, 19, "too_few_readings"),
        (200, 0, "too_few_readings"),
        (0, 0, "no_readings"),
    ],
)
def test_route_needs_enough_readings_in_each_direction(
    outbound, inbound, reason
):
    assert settings.SPLIT_MIN_READINGS == 20
    readings = _readings(
        SAME_STREET,
        np.linspace(0, 1000, outbound),
        np.linspace(1000, 2000, inbound),
    )
    result = _split_one(SAME_STREET, readings)
    point = _only(result.split_points)
    assert (point["readings_0"], point["readings_1"]) == (outbound, inbound)
    if reason is None:
        assert pd.isna(point["excluded_reason"])
        assert len(result.route_directions) == 2
        return
    assert point["excluded_reason"] == reason
    assert pd.isna(point["split_m"])
    assert pd.isna(point["fit"])
    assert point.geometry is None
    assert result.route_directions.empty
    assert result.stops.empty


def test_route_that_fits_badly_is_excluded_with_its_fit():
    # Both directions all over a loop that never repeats a street.
    loop: Coords = [(0, 0), (500, 0), (500, 500), (0, 500), (0, 0)]
    readings = _readings(loop, range(0, 2000, 25), range(0, 2000, 25))
    result = _split_one(loop, readings)
    point = _only(result.split_points)
    assert point["excluded_reason"] == "poor_fit"
    assert point["fit"] == pytest.approx(0.5, abs=0.05)
    assert result.route_directions.empty
    assert result.stops.empty


def _parked(
    coords: Coords, along: float, direction_id: int, count: int, vehicle_id: str
) -> pd.DataFrame:
    """A bus standing at one place, reporting always the same direction."""
    reports = [along] * count
    readings = (
        _readings(coords, reports, [])
        if direction_id == 0
        else _readings(coords, [], reports)
    )
    return readings.assign(vehicle_id=vehicle_id)


def test_a_parked_bus_with_the_wrong_direction_does_not_exclude_the_route():
    moving = _readings(SAME_STREET, range(0, 1001, 40), range(1000, 2001, 40))
    # Off the return half: 300 readings of one bus at the same place.
    readings = pd.concat(
        [moving, _parked(AROUND_BLOCK, 1150, 1, 300, "parked")],
        ignore_index=True,
    )
    point = _only(_split_one(SAME_STREET, readings).split_points)
    assert pd.isna(point["excluded_reason"])
    assert point["split_m"] == pytest.approx(1000, abs=40)
    assert point["fit"] >= settings.SPLIT_MIN_FIT
    # The counts are still of all the readings.
    assert point["readings_1"] == (readings["direction_id"] == 1).sum()


def test_buses_that_move_off_the_half_still_exclude_the_route():
    moving = _readings(SAME_STREET, range(0, 1001, 40), range(1000, 2001, 40))
    # Ten readings 40 m apart, on a street that is not in the shape.
    off = _readings([(500, 100), (500, 600)], [], range(0, 400, 40))
    readings = pd.concat(
        [moving, off.assign(vehicle_id="off")], ignore_index=True
    )
    point = _only(_split_one(SAME_STREET, readings).split_points)
    assert point["excluded_reason"] == "poor_fit"
    assert point["fit"] == pytest.approx(26 / 36)


def test_a_route_that_fits_is_judged_by_all_its_readings():
    # Counting each stand once would leave 1 reading in direction 0.
    readings = pd.concat(
        [
            _parked(SAME_STREET, 200, 0, 30, "parked"),
            _readings(SAME_STREET, [], range(1000, 2001, 40)),
        ],
        ignore_index=True,
    )
    point = _only(_split_one(SAME_STREET, readings).split_points)
    assert pd.isna(point["excluded_reason"])
    assert point["fit"] == 1.0


def test_too_few_moving_readings_give_no_second_chance():
    readings = pd.concat(
        [
            _readings(SAME_STREET, range(0, 1001, 40), range(1500, 2001, 100)),
            _parked(AROUND_BLOCK, 1150, 1, 300, "parked"),
        ],
        ignore_index=True,
    )
    point = _only(_split_one(SAME_STREET, readings).split_points)
    assert point["excluded_reason"] == "poor_fit"


def test_fit_is_the_share_of_the_worst_direction():
    # All of direction 0 fits, but 4 of the 40 in direction 1 are in the part
    # only direction 0 uses.
    loop: Coords = [(0, 0), (500, 0), (500, 500), (0, 500), (0, 0)]
    readings = _readings(
        loop, range(0, 1000, 5), [100, 110, 120, 130, *range(1100, 1820, 20)]
    )
    point = _only(_split_one(loop, readings).split_points)
    assert point["fit"] == pytest.approx(0.9)
    assert point["excluded_reason"] == "poor_fit"


def test_single_direction_without_shape_is_excluded():
    readings = _readings(SAME_STREET, range(0, 1001, 40), range(1000, 2001, 40))
    result = split.split_routes(
        readings,
        _shapes(a=SAME_STREET),
        _route_directions(("A", 0, None)),
        _stops(SAME_STREET, []),
    )
    assert _only(result.split_points)["excluded_reason"] == "no_shape"
    assert result.route_directions.empty


def test_route_with_two_directions_passes_unchanged():
    shapes = _shapes(a=SAME_STREET, b=[(0, 0), (900, 0)], c=[(900, 5), (0, 5)])
    route_directions = _route_directions(
        ("A", 0, "s_a"), ("B", 0, "s_b"), ("B", 1, "s_c")
    )
    stops_b = pd.concat(
        [
            _stops([(0, 0), (900, 0)], [0, 450], route_id="B"),
            _stops([(900, 5), (0, 5)], [0, 900], route_id="B", direction_id=1),
        ],
        ignore_index=True,
    )
    stops = pd.concat(
        [_stops(SAME_STREET, [0, 1500]), stops_b], ignore_index=True
    )
    readings = pd.concat(
        [
            _readings(SAME_STREET, range(0, 1001, 40), range(1000, 2001, 40)),
            # A two-direction route in the readings is not looked at.
            _readings([(0, 0), (900, 0)], [1, 2], [3], route_id="B"),
        ]
    )
    result = split.split_routes(readings, shapes, route_directions, stops)

    assert result.split_points["route_id"].tolist() == ["A"]
    out = result.route_directions
    assert out["route_id"].tolist() == ["A", "A", "B", "B"]
    b = out[out["route_id"] == "B"]
    assert b["direction_id"].tolist() == [0, 1]
    assert b["shape_id"].tolist() == ["s_b", "s_c"]
    assert b["length_m"].tolist() == [900, 900]
    assert b.geometry.tolist() == shapes.geometry.tolist()[1:]
    pd.testing.assert_frame_equal(
        result.stops[result.stops["route_id"] == "B"].reset_index(drop=True),
        stops_b,
    )


def test_order_of_the_inputs_does_not_change_the_result():
    rng = np.random.default_rng(7)
    readings = _readings(
        AROUND_BLOCK, rng.uniform(0, 1500, 90), rng.uniform(1400, 3200, 70)
    )
    shapes = _shapes(a=AROUND_BLOCK, b=[(0, 0), (900, 0)])
    route_directions = _route_directions(
        ("A", 0, "s_a"), ("B", 0, "s_b"), ("B", 1, "s_b")
    )
    stops = _stops(AROUND_BLOCK, [0, 900, 1450, 2000, 3200])
    expected = split.split_routes(readings, shapes, route_directions, stops)
    shuffled = split.split_routes(
        readings.sample(frac=1, random_state=1),
        shapes[::-1],
        route_directions[::-1],
        stops[::-1],
    )
    for name in ("split_points", "route_directions", "stops"):
        pd.testing.assert_frame_equal(
            getattr(shuffled, name), getattr(expected, name), check_exact=True
        )


@pytest.mark.parametrize("with_readings", [True, False])
def test_outputs_keep_columns_types_and_crs_even_when_empty(with_readings):
    along = range(0, 1001, 40) if with_readings else []
    readings = _readings(SAME_STREET, along, [1000 + a for a in along])
    result = _split_one(SAME_STREET, readings)
    assert {k: str(v) for k, v in result.split_points.dtypes.items()} == {
        "route_id": "str",
        "shape_id": "str",
        "readings_0": "int64",
        "readings_1": "int64",
        "split_m": "float64",
        "slack_m": "float64",
        "fit": "float64",
        "excluded_reason": "str",
        "geometry": "geometry",
    }
    assert {k: str(v) for k, v in result.route_directions.dtypes.items()} == {
        "route_id": "str",
        "direction_id": "int64",
        "shape_id": "str",
        "length_m": "float64",
        "geometry": "geometry",
    }
    assert {k: str(v) for k, v in result.stops.dtypes.items()} == {
        "route_id": "str",
        "direction_id": "int64",
        "stop_sequence": "int64",
        "stop_id": "str",
        "stop_name": "str",
        "distance_along_m": "float64",
        "distance_from_shape_m": "float64",
        "geometry": "geometry",
    }
    for table in (result.split_points, result.route_directions, result.stops):
        assert table.crs == CRS
