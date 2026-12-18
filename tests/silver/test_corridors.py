"""Tests for the stretches of shape that run along a corridor."""

from collections.abc import Sequence

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import shapely

from peabiru.silver import corridors

CRS = "EPSG:31983"
Coords = Sequence[tuple[float, float]]
Stretch = tuple[str, int, float, float, int]

# A corridor that goes 2 km east, on y = 0.
EAST: Coords = [(0, 0), (2000, 0)]


def _layer(
    *rows: tuple[int, Coords],
    status: str = "Em Operação",
    origin: str = "SPtrans",
) -> gpd.GeoDataFrame:
    """A corridor layer, with the columns of GeoSampa that matter."""
    return gpd.GeoDataFrame(
        {
            "cd_identificador": range(1, len(rows) + 1),
            "cd_identificador_original": [corridor for corridor, _ in rows],
            "nm_origem": origin,
            "dc_tipo_status_corredor_onibus": status,
        },
        geometry=[shapely.LineString(coords) for _, coords in rows],
        crs=CRS,
    )


def _routes(*rows: tuple[str, int, Coords]) -> gpd.GeoDataFrame:
    lines = [shapely.LineString(coords) for _, _, coords in rows]
    return gpd.GeoDataFrame(
        {
            "route_id": pd.Series([row[0] for row in rows], dtype="str"),
            "direction_id": pd.Series([row[1] for row in rows], dtype="int64"),
            "length_m": [line.length for line in lines],
        },
        geometry=lines,
        crs=CRS,
    )


def _find(coords: Coords, layer: gpd.GeoDataFrame) -> list[Stretch]:
    found = corridors.find_stretches(_routes(("A", 0, coords)), layer)
    return _rows(found)


def _rows(stretches: pd.DataFrame) -> list[Stretch]:
    return [
        (route, direction, round(start, 1), round(end, 1), corridor)
        for route, direction, start, end, corridor in stretches.itertuples(
            index=False, name=None
        )
    ]


def _stretches(*rows: Stretch) -> pd.DataFrame:
    return pd.DataFrame(
        rows,
        columns=["route_id", "direction_id", "from_m", "to_m", "corridor_id"],
    ).astype({"route_id": "str", "from_m": "float64", "to_m": "float64"})


def _readings(*rows: tuple[str, int, float | None]) -> pd.DataFrame:
    return pd.DataFrame(
        rows, columns=["route_id", "direction_id", "distance_along_m"]
    ).astype({"route_id": "str", "distance_along_m": "float64"})


def test_shape_along_the_corridor_is_one_stretch():
    assert _find([(500, 10), (1500, 10)], _layer((7, EAST))) == [
        ("A", 0, 0, 1000, 7)
    ]


def test_stretch_is_measured_from_the_start_of_the_shape():
    # Comes from the north, turns onto the corridor, then leaves to the north.
    # It is within 30 m of the corridor from 30 m before each turn.
    shape = [(500, 400), (500, 0), (1100, 0), (1100, 400)]
    assert _find(shape, _layer((7, EAST))) == [("A", 0, 370, 1030, 7)]


def test_shape_that_only_crosses_gets_nothing():
    assert _find([(500, -900), (500, 900)], _layer((7, EAST))) == []


def test_parallel_street_past_the_maximum_distance_gets_nothing():
    layer = _layer((7, EAST))
    assert _find([(0, 31), (2000, 31)], layer) == []
    assert _find([(0, 29), (2000, 29)], layer) == [("A", 0, 0, 2000, 7)]


@pytest.mark.parametrize(("length", "count"), [(299, 0), (301, 1)])
def test_stretch_has_a_minimum_length(length, count):
    shape = [(500, 0), (500 + length, 0)]
    assert len(_find(shape, _layer((7, EAST)))) == count


@pytest.mark.parametrize(
    ("gap", "expected"),
    [
        (48, [("A", 0, 0, 1000, 7)]),
        (52, [("A", 0, 0, 474, 7), ("A", 0, 526, 1000, 7)]),
    ],
)
def test_short_gap_does_not_break_a_stretch(gap, expected):
    # Two features of one corridor whose 30 m surroundings are `gap` apart.
    half = gap / 2 + 30
    layer = _layer(
        (7, [(0, 0), (500 - half, 0)]), (7, [(500 + half, 0), EAST[1]])
    )
    assert _find([(0, 0), (1000, 0)], layer) == expected


def test_gap_can_join_pieces_that_are_too_short_alone():
    layer = _layer((7, [(0, 0), (170, 0)]), (7, [(270, 0), (440, 0)]))
    assert _find([(0, 0), (440, 0)], layer) == [("A", 0, 0, 440, 7)]


def test_features_of_one_corridor_count_together():
    layer = _layer((7, [(0, 0), (200, 0)]), (7, [(200, 0), (400, 0)]))
    assert _find([(0, 0), (400, 0)], layer) == [("A", 0, 0, 400, 7)]


def test_shape_that_comes_back_on_the_same_street():
    # 1 km on the corridor, 1 km away from it, and the same way back.
    shape = [(1000, 0), (2000, 0), (2000, 900), (2000, 0), (1000, 0)]
    assert _find(shape, _layer((7, EAST))) == [
        ("A", 0, 0, 1030, 7),
        ("A", 0, 2770, 3800, 7),
    ]


def test_longest_stretch_wins_where_two_corridors_overlap():
    # Corridor 3 shares 400 m with corridor 7 and goes on alone.
    layer = _layer((7, [(0, 0), (1000, 0)]), (3, [(600, 0), (1500, 0)]))
    assert _find([(0, 0), (1500, 0)], layer) == [
        ("A", 0, 0, 1030, 7),
        ("A", 0, 1030, 1500, 3),
    ]


def test_stretch_inside_a_longer_one_disappears():
    layer = _layer((7, EAST), (3, [(600, 10), (1200, 10)]))
    assert _find([(0, 0), (2000, 0)], layer) == [("A", 0, 0, 2000, 7)]


def test_lowest_id_wins_a_tie():
    for layer in (_layer((7, EAST), (3, EAST)), _layer((3, EAST), (7, EAST))):
        assert _find(EAST, layer) == [("A", 0, 0, 2000, 3)]


@pytest.mark.parametrize(
    "other",
    [
        {"status": "Futuro"},
        {"status": "Em Implantação"},
        {"origin": "EMTU"},
    ],
)
def test_only_operating_sptrans_corridors_count(other):
    far = _layer((1, [(0, 9000), (2000, 9000)]))
    layer = pd.concat([far, _layer((7, EAST), **other)], ignore_index=True)
    assert _find(EAST, layer) == []


def test_layer_without_usable_corridors_is_an_error():
    with pytest.raises(ValueError, match="no corridor"):
        _find(EAST, _layer((7, EAST), status="Operando"))


def test_order_of_the_inputs_does_not_change_the_result():
    routes = _routes(
        ("B", 0, [(0, 5), (1500, 5)]),
        ("A", 1, [(1500, 0), (0, 0)]),
        ("A", 0, [(0, 0), (1500, 0)]),
        ("C", 0, [(0, 500), (1500, 500)]),
    )
    layer = _layer((7, [(0, 0), (1000, 0)]), (3, [(600, 0), (1500, 0)]))
    found = corridors.find_stretches(routes, layer)
    assert _rows(found) == [
        ("A", 0, 0, 1030, 7),
        ("A", 0, 1030, 1500, 3),
        ("A", 1, 0, 470, 3),
        ("A", 1, 470, 1500, 7),
        ("B", 0, 0, 1029.6, 7),
        ("B", 0, 1029.6, 1500, 3),
    ]
    pd.testing.assert_frame_equal(
        corridors.find_stretches(routes[::-1], layer[::-1]),
        found,
        check_exact=True,
    )


@pytest.mark.parametrize("y", [0, 500])
def test_stretches_keep_columns_and_types_even_when_empty(y):
    found = corridors.find_stretches(
        _routes(("A", 0, [(0, y), (1500, y)])), _layer((7, EAST))
    )
    assert found.empty == (y == 500)
    assert {k: str(v) for k, v in found.dtypes.items()} == {
        "route_id": "str",
        "direction_id": "int64",
        "from_m": "float64",
        "to_m": "float64",
        "corridor_id": "int64",
    }


def test_reading_takes_the_corridor_of_its_stretch():
    stretches = _stretches(
        ("A", 0, 100, 500, 7), ("A", 0, 800, 1200, 3), ("A", 1, 0, 300, 5)
    )
    readings = _readings(
        ("A", 0, 900),
        ("A", 0, 99),
        ("A", 0, 100),
        ("A", 0, 500),
        ("A", 0, 501),
        ("A", 1, 200),
        ("A", 0, None),
        ("B", 0, 200),
        ("A", 0, 1300),
    )
    found = corridors.assign_corridors(readings, stretches)["corridor_id"]
    expected = [3, None, 7, 7, None, 5, None, None, None]
    assert found.dtype == "Int64"
    assert [None if pd.isna(c) else c for c in found] == expected


def test_place_where_two_stretches_meet_belongs_to_the_second():
    stretches = _stretches(("A", 0, 0, 500, 7), ("A", 0, 500, 900, 3))
    found = corridors.assign_corridors(_readings(("A", 0, 500)), stretches)
    assert found["corridor_id"].tolist() == [3]


def test_readings_keep_rows_order_index_and_columns():
    rng = np.random.default_rng(7)
    readings = _readings(*[("A", 0, d) for d in rng.uniform(0, 900, 50)])
    readings["reading_id"] = [f"r{i}" for i in range(50)]
    # Repeated labels, as after a concat.
    readings.index = pd.Index(rng.integers(0, 9, 50), name="label")
    before = readings.copy()
    out = corridors.assign_corridors(
        readings, _stretches(("A", 0, 100, 500, 7))
    )
    pd.testing.assert_frame_equal(readings, before)
    pd.testing.assert_frame_equal(out.drop(columns="corridor_id"), before)
    inside = before["distance_along_m"].between(100, 500)
    assert (out["corridor_id"].notna() == inside).all()


@pytest.mark.parametrize("empty", ["readings", "stretches", "distances"])
def test_nothing_to_assign(empty):
    readings = _readings(("A", 0, None if empty == "distances" else 200))
    stretches = _stretches(("A", 0, 100, 500, 7))
    if empty == "readings":
        readings = readings[:0]
    if empty == "stretches":
        stretches = stretches[:0]
    found = corridors.assign_corridors(readings, stretches)["corridor_id"]
    assert len(found) == len(readings)
    assert found.dtype == "Int64"
    assert found.isna().all()
