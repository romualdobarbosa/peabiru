"""Tests for the corridors drawn on the map of the site."""

from collections.abc import Sequence
import json
import pathlib

import geopandas as gpd
import pytest
import shapely

from peabiru.replay import reference

DATA = pathlib.Path(__file__).parents[2] / "data"
CORRIDORS = DATA / "gold" / "amostra-2026-12-18" / "corridors.parquet"
needs_sample = pytest.mark.skipif(
    not CORRIDORS.is_file(),
    reason=f"needs the local gold, with corridors, out of git: {CORRIDORS}",
)

CRS = "EPSG:31983"
Coords = Sequence[tuple[float, float]]
# Praça da Sé, in EPSG:31983 and in WGS 84.
SE_M = (333_274.0, 7_394_584.0)


def _layer(*rows: tuple[int, str, list[Coords]]) -> gpd.GeoDataFrame:
    """Corridors with id, name and lines in meters from Praça da Sé."""
    shapes = [
        shapely.MultiLineString(
            [[(SE_M[0] + x, SE_M[1] + y) for x, y in line] for line in row[2]]
        )
        for row in rows
    ]
    return gpd.GeoDataFrame(
        {
            "corridor_id": [row[0] for row in rows],
            "corridor_name": [row[1] for row in rows],
        },
        geometry=gpd.GeoSeries(shapes, crs=CRS).to_crs("OGC:CRS84"),
    ).rename_geometry("geography")


def _in_meters(feature: dict) -> shapely.Geometry:
    shape = shapely.geometry.shape(feature["geometry"])
    return gpd.GeoSeries([shape], crs="EPSG:4326").to_crs(CRS).iloc[0]


def test_each_corridor_is_a_feature_sorted_by_id():
    layer = _layer(
        (7, "CORREDOR SUL", [[(0, 0), (500, 0)], [(0, 20), (500, 20)]]),
        (3, "CORREDOR NORTE", [[(0, 90), (500, 90)]]),
    )
    collection = reference.corridor_features(layer)
    assert collection["type"] == "FeatureCollection"
    found = [
        (f["type"], f["id"], f["properties"], len(f["geometry"]["coordinates"]))
        for f in collection["features"]
    ]
    assert found == [
        ("Feature", 3, {"name": "CORREDOR NORTE"}, 1),
        ("Feature", 7, {"name": "CORREDOR SUL"}, 2),
    ]


def test_coordinates_are_wgs84_with_longitude_first():
    layer = _layer((1, "A", [[(0, 0), (500, 0)]]))
    (feature,) = reference.corridor_features(layer)["features"]
    assert feature["geometry"]["type"] == "MultiLineString"
    lon, lat = feature["geometry"]["coordinates"][0][0]
    assert lon == pytest.approx(-46.633, abs=2e-3)
    assert lat == pytest.approx(-23.550, abs=2e-3)


def test_tolerance_is_in_meters():
    # A bend of 1.5 m goes away and one of 4 m stays, with 2 m of tolerance.
    line = [(0, 0), (200, 1.5), (400, 0), (600, 4), (800, 0)]
    layer = _layer((1, "A", [line]))
    (feature,) = reference.corridor_features(layer, tolerance_m=2)["features"]
    along = [
        round(x - SE_M[0])
        for x, _ in shapely.get_coordinates(_in_meters(feature))
    ]
    assert along == [0, 400, 600, 800]


def test_layer_without_corridors_is_refused():
    with pytest.raises(ValueError, match="no corridor"):
        reference.corridor_features(_layer((1, "A", [[(0, 0), (1, 1)]]))[:0])


@needs_sample
def test_real_corridors_stay_within_the_tolerance(tmp_path):
    path = tmp_path / "reference.json"
    again = tmp_path / "again.json"
    reference.write_reference(CORRIDORS, path)
    reference.write_reference(CORRIDORS, again)
    assert path.read_bytes() == again.read_bytes()

    layer = gpd.read_parquet(CORRIDORS).set_index("corridor_id").sort_index()
    features = json.loads(path.read_text("utf-8"))["features"]
    assert [(f["id"], f["properties"]["name"]) for f in features] == list(
        layer["corridor_name"].items()
    )
    in_meters = layer.geometry.to_crs(CRS)
    for feature in features:
        original = in_meters[feature["id"]]
        vertices = shapely.points(shapely.get_coordinates(original))
        away = shapely.distance(vertices, _in_meters(feature)).max()
        # Six decimals of a degree add less than 10 cm.
        assert away < reference.TOLERANCE_M + 0.1
