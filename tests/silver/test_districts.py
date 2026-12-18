"""Tests for the district of each reading, on a small city.

The city is a 200 m by 100 m rectangle. Two districts of 100 m split it,
except for a gap of 2 m between them, from y = 60 up:

    y=100 +--------+  +--------+
          |  "02"  |  |  "01"  |
    y=60  |        +--+        |
          |        |           |
    y=0   +--------+-----------+
         x=0     x=100       x=200
"""

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import shapely

from peabiru.silver import districts
from peabiru.silver import settings

CRS = "EPSG:31983"
WEST = shapely.Polygon(
    [(0, 0), (100, 0), (100, 60), (99, 60), (99, 100), (0, 100)]
)
EAST = shapely.Polygon(
    [(100, 0), (200, 0), (200, 100), (101, 100), (101, 60), (100, 60)]
)


def _districts() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        {
            "cd_distrito_municipal": ["02", "01"],
            "cd_identificador_subprefeitura": [7, 9],
        },
        geometry=[WEST, EAST],
        crs=CRS,
    )


def _boundary() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        {"name": ["city"]}, geometry=[shapely.box(0, 0, 200, 100)], crs=CRS
    )


def _readings(*positions: tuple[float, float]) -> pd.DataFrame:
    x, y = np.array(positions, dtype=float).reshape(-1, 2).T
    return pd.DataFrame(
        {"reading_id": [f"r{i}" for i in range(len(x))], "x": x, "y": y}
    )


def _assign(*positions: tuple[float, float]) -> pd.DataFrame:
    return districts.assign_districts(
        _readings(*positions), _districts(), _boundary()
    )


def test_reading_inside_gets_its_district_and_subprefecture():
    result = _assign((50, 50), (150, 50))

    assert result["district_id"].tolist() == ["02", "01"]
    assert result["subprefecture_id"].tolist() == [7, 9]
    assert result["distance_outside_city_m"].tolist() == [0, 0]


def test_reading_outside_has_the_distance_and_no_district():
    result = _assign((-30, 50), (203, 104))

    assert result["district_id"].isna().all()
    assert result["subprefecture_id"].isna().all()
    assert result["distance_outside_city_m"].tolist() == [30, 5]


def test_reading_on_a_shared_border_gets_the_lowest_code():
    result = _assign((100, 30))

    assert result["district_id"].tolist() == ["01"]
    assert result["subprefecture_id"].tolist() == [9]


def test_reading_in_overlapping_districts_gets_the_lowest_code():
    layer = _districts().set_geometry(
        [shapely.box(0, 0, 120, 100), shapely.box(80, 0, 200, 100)], crs=CRS
    )

    result = districts.assign_districts(
        _readings((100, 50)), layer, _boundary()
    )

    assert result["district_id"].tolist() == ["01"]


def test_reading_on_the_city_border_is_inside():
    result = _assign((0, 50), (200, 100))

    assert result["district_id"].tolist() == ["02", "01"]
    assert result["distance_outside_city_m"].tolist() == [0, 0]


def test_reading_in_a_gap_gets_the_nearest_district():
    # The middle of the gap is as far from one district as from the other.
    result = _assign((99.5, 90), (100.5, 90), (100, 90))

    assert result["district_id"].tolist() == ["02", "01", "01"]
    assert result["distance_outside_city_m"].tolist() == [0, 0, 0]


def test_district_past_the_city_boundary_does_not_count():
    # The layers do not share edges exactly: the boundary decides.
    boundary = _boundary().set_geometry([shapely.box(1, 0, 200, 100)], crs=CRS)

    result = districts.assign_districts(
        _readings((0.5, 50)), _districts(), boundary
    )

    assert result["district_id"].isna().all()
    assert result["distance_outside_city_m"].tolist() == [0.5]


def test_order_of_readings_and_districts_does_not_matter():
    rng = np.random.default_rng(0)
    # Integer positions, so many fall on borders and in the gap.
    readings = _readings(*rng.integers([-20, -20], [221, 121], (3000, 2)))
    shuffled = readings.sample(frac=1, random_state=1)

    result = districts.assign_districts(readings, _districts(), _boundary())
    other = districts.assign_districts(
        shuffled, _districts().iloc[::-1], _boundary()
    )

    pd.testing.assert_index_equal(other.index, shuffled.index)
    pd.testing.assert_frame_equal(other.sort_index(), result)
    inside = result["distance_outside_city_m"] == 0
    assert 0 < inside.sum() < len(result)
    assert (result["district_id"].notna() == inside).all()
    assert (result["subprefecture_id"].notna() == inside).all()


def test_input_is_kept_and_not_changed():
    # A repeated index, as after concatenating parts.
    readings = _readings((150, 50), (-30, 50), (50, 50))
    readings.index = [4, 4, 1]
    before = readings.copy()

    result = districts.assign_districts(readings, _districts(), _boundary())

    pd.testing.assert_frame_equal(readings, before)
    pd.testing.assert_frame_equal(result[list(before.columns)], before)
    assert list(result.columns) == [
        *before.columns,
        "district_id",
        "subprefecture_id",
        "distance_outside_city_m",
    ]


@pytest.mark.parametrize("positions", [[], [(50, 50)], [(-30, 50)]])
def test_types_do_not_depend_on_the_readings(positions):
    result = _assign(*positions)

    assert len(result) == len(positions)
    assert result["district_id"].dtype == "str"
    assert result["subprefecture_id"].dtype == "Int64"
    assert result["distance_outside_city_m"].dtype == "float64"


def test_is_outside_city_only_past_the_limit():
    limit = settings.OUTSIDE_CITY_M
    result = _assign((50, 50), (-30, 50), (-limit, 50), (-limit - 1, 50))

    outside = districts.is_outside_city(result)

    assert outside.tolist() == [False, False, False, True]


def test_reading_that_could_not_be_projected_is_outside_city():
    # pyproj returns infinity for an impossible latitude.
    result = _assign((np.inf, np.inf), (np.nan, np.nan), (50, 50))

    assert result["district_id"].isna().tolist() == [True, True, False]
    assert districts.is_outside_city(result).tolist() == [True, True, False]
