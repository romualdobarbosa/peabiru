"""Tests for the corridors drawn on the map of the site."""

from collections.abc import Sequence
import json
import pathlib

import geopandas as gpd
import pytest
import shapely

from peabiru.gold import load
from peabiru.replay import reference

DATA = pathlib.Path(__file__).parents[2] / "data"
CORRIDORS = DATA / "reference" / "corridors.parquet"
needs_reference = pytest.mark.skipif(
    not CORRIDORS.is_file(),
    reason=f"needs the local reference, out of git: {CORRIDORS}",
)

CRS = "EPSG:31983"
Coords = Sequence[tuple[float, float]]
# Praça da Sé, in EPSG:31983 and in WGS 84.
SE_M = (333_274.0, 7_394_584.0)
IN_OPERATION = "Em Operação"


def _layer(*rows: tuple[int, str, str, Coords]) -> gpd.GeoDataFrame:
    """Features with corridor, name, status and meters from Praça da Sé."""
    return gpd.GeoDataFrame(
        {
            "cd_identificador": range(1, len(rows) + 1),
            "cd_identificador_original": [row[0] for row in rows],
            "nm_corredor": [row[1] for row in rows],
            "nm_origem": "SPtrans",
            "dc_tipo_status_corredor_onibus": [row[2] for row in rows],
        },
        geometry=[
            shapely.LineString([(SE_M[0] + x, SE_M[1] + y) for x, y in row[3]])
            for row in rows
        ],
        crs=CRS,
    )


def _in_meters(feature: dict) -> shapely.Geometry:
    shape = shapely.geometry.shape(feature["geometry"])
    return gpd.GeoSeries([shape], crs="EPSG:4326").to_crs(CRS).iloc[0]


def test_features_of_a_corridor_are_one_with_the_name_of_the_gold():
    layer = _layer(
        (7, "CORREDOR SUL - TRECHO B", IN_OPERATION, [(0, 0), (500, 0)]),
        (7, "CORREDOR SUL", IN_OPERATION, [(0, 20), (500, 20)]),
        (3, "CORREDOR NORTE", IN_OPERATION, [(0, 90), (500, 90)]),
        (9, "CORREDOR FUTURO", "Projeto", [(0, 50), (500, 50)]),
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
    layer = _layer((1, "A", IN_OPERATION, [(0, 0), (500, 0)]))
    (feature,) = reference.corridor_features(layer)["features"]
    assert feature["geometry"]["type"] == "MultiLineString"
    lon, lat = feature["geometry"]["coordinates"][0][0]
    assert lon == pytest.approx(-46.633, abs=2e-3)
    assert lat == pytest.approx(-23.550, abs=2e-3)


def test_tolerance_is_in_meters():
    # A bend of 1.5 m goes away and one of 4 m stays, with 2 m of tolerance.
    line = [(0, 0), (200, 1.5), (400, 0), (600, 4), (800, 0)]
    layer = _layer((1, "A", IN_OPERATION, line))
    (feature,) = reference.corridor_features(layer, tolerance_m=2)["features"]
    along = [
        round(x - SE_M[0])
        for x, _ in shapely.get_coordinates(_in_meters(feature))
    ]
    assert along == [0, 400, 600, 800]


def test_layer_without_corridors_in_operation_is_refused():
    layer = _layer((9, "FUTURO", "Projeto", [(0, 0), (500, 0)]))
    with pytest.raises(ValueError, match="no corridor"):
        reference.corridor_features(layer)


@needs_reference
def test_real_corridors_stay_within_the_tolerance(tmp_path):
    path = tmp_path / "reference.json"
    again = tmp_path / "again.json"
    reference.write_reference(CORRIDORS, path)
    reference.write_reference(CORRIDORS, again)
    assert path.read_bytes() == again.read_bytes()

    layer = gpd.read_parquet(CORRIDORS)
    features = json.loads(path.read_text("utf-8"))["features"]
    names = load.corridor_names(layer)
    assert [(f["id"], f["properties"]["name"]) for f in features] == list(
        names.itertuples(index=False, name=None)
    )
    in_operation = layer[
        (layer["dc_tipo_status_corredor_onibus"] == IN_OPERATION)
        & (layer["nm_origem"] == "SPtrans")
    ]
    for feature in features:
        code = in_operation["cd_identificador_original"]
        original = in_operation[code == feature["id"]].geometry
        vertices = shapely.points(shapely.get_coordinates(original))
        away = shapely.distance(vertices, _in_meters(feature)).max()
        # Six decimals of a degree add less than 10 cm.
        assert away < reference.TOLERANCE_M + 0.1
