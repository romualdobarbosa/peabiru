"""Tests for downloading the GeoSampa layers and the city boundary.

The files in ``tests/fixtures/geosampa_mini/`` are whole WFS GetFeature
answers (GeoJSON, EPSG:31983), one per layer. A mock WFS serves them a page
at a time, honouring ``startIndex`` and ``count``, so no test touches the
network. The mini city has two 2 km x 2 km subprefectures side by side
(x 330000 to 334000, y 7390000 to 7392000), three districts and two
corridors.
"""

import datetime as dt
import json
import pathlib

import geopandas as gpd
import httpx
import pytest
import shapely
import typer.testing

from peabiru import cli
from peabiru.reference import geosampa
from peabiru.reference import manifest
from peabiru.reference import validate

FIXTURE = pathlib.Path(__file__).parent.parent / "fixtures" / "geosampa_mini"
DATE = dt.date(2026, 12, 17)


class FakeWfs:
    """Serves the fixture layers like GeoServer, recording each request."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        params = request.url.params
        layer = params["typeNames"].removeprefix("geoportal:")
        answer = json.loads(
            (FIXTURE / f"{layer}.json").read_text(encoding="utf-8")
        )
        start = int(params.get("startIndex", 0))
        count = int(params.get("count", 30000))
        page = answer["features"][start : start + count]
        answer["features"] = page
        answer["numberReturned"] = len(page)
        return httpx.Response(200, json=answer)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


@pytest.fixture
def wfs() -> FakeWfs:
    return FakeWfs()


@pytest.fixture
def built(tmp_path, wfs) -> pathlib.Path:
    geosampa.build(tmp_path, download_date=DATE, transport=wfs.transport())
    return tmp_path


def test_fetch_layer_reads_features_in_epsg_31983(wfs):
    with httpx.Client(transport=wfs.transport()) as client:
        layer = geosampa.fetch_layer(client, "subprefeitura")

    assert layer.crs.to_epsg() == 31983
    assert list(layer["feature_id"]) == ["subprefeitura.1", "subprefeitura.2"]
    assert list(layer["nm_subprefeitura"]) == ["OESTE", "LESTE"]
    assert layer.geometry.iloc[0].bounds == (330000, 7390000, 332000, 7392000)


def test_fetch_layer_asks_for_geojson_in_epsg_31983(wfs):
    with httpx.Client(transport=wfs.transport()) as client:
        geosampa.fetch_layer(client, "distrito_municipal")

    params = wfs.requests[0].url.params
    assert str(wfs.requests[0].url).startswith(geosampa.WFS_URL)
    assert params["service"] == "WFS"
    assert params["request"] == "GetFeature"
    assert params["typeNames"] == "geoportal:distrito_municipal"
    assert params["outputFormat"] == "application/json"
    assert params["srsName"] == "EPSG:31983"


def test_fetch_layer_follows_pages(wfs):
    with httpx.Client(transport=wfs.transport()) as client:
        layer = geosampa.fetch_layer(client, "distrito_municipal", page_size=2)

    assert len(layer) == 3
    starts = [int(r.url.params["startIndex"]) for r in wfs.requests]
    assert starts == [0, 2]


def test_fetch_layer_stops_on_exact_last_page(wfs):
    with httpx.Client(transport=wfs.transport()) as client:
        layer = geosampa.fetch_layer(client, "subprefeitura", page_size=2)

    assert len(layer) == 2
    starts = [int(r.url.params["startIndex"]) for r in wfs.requests]
    assert starts == [0, 2]


def test_fetch_layer_rejects_other_crs():
    answer = json.loads(
        (FIXTURE / "subprefeitura.json").read_text(encoding="utf-8")
    )
    answer["crs"]["properties"]["name"] = "urn:ogc:def:crs:EPSG::4326"
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=answer))

    with (
        httpx.Client(transport=transport) as client,
        pytest.raises(ValueError, match="4326"),
    ):
        geosampa.fetch_layer(client, "subprefeitura")


def test_fetch_layer_raises_on_http_error():
    transport = httpx.MockTransport(lambda _: httpx.Response(503))

    with (
        httpx.Client(transport=transport) as client,
        pytest.raises(httpx.HTTPStatusError),
    ):
        geosampa.fetch_layer(client, "subprefeitura")


def test_build_writes_one_geoparquet_per_layer(built):
    expected = {
        "corridors.parquet": 2,
        "subprefectures.parquet": 2,
        "districts.parquet": 3,
    }
    for name, count in expected.items():
        layer = gpd.read_parquet(built / name)
        assert len(layer) == count
        assert layer.crs.to_epsg() == 31983


def test_build_keeps_wfs_attributes(built):
    districts = gpd.read_parquet(built / "districts.parquet")

    assert list(districts["cd_identificador_subprefeitura"]) == [1, 1, 2]
    assert list(districts["feature_id"]) == [
        "distrito_municipal.1",
        "distrito_municipal.2",
        "distrito_municipal.3",
    ]


def test_city_boundary_dissolves_subprefectures(built):
    boundary = gpd.read_parquet(built / "city_boundary.parquet")

    assert len(boundary) == 1
    assert boundary.crs.to_epsg() == 31983
    expected = shapely.box(330000, 7390000, 334000, 7392000)
    geometry = boundary.geometry.iloc[0]
    assert geometry.area == pytest.approx(expected.area)
    assert geometry.symmetric_difference(expected).area == pytest.approx(0)


def test_build_records_manifest_entries(built):
    entries = manifest.read(built / manifest.FILE_NAME)

    assert set(entries) == {
        "corridors.parquet",
        "subprefectures.parquet",
        "districts.parquet",
        "city_boundary.parquet",
    }
    districts = entries["districts.parquet"]
    assert districts["source"] == geosampa.SOURCE
    assert districts["license"] == "CC BY-SA 4.0"
    assert districts["date"] == "2026-12-17"
    assert districts["crs"] == "EPSG:31983"
    assert districts["feature_count"] == 3
    assert "typeNames=geoportal:distrito_municipal" in districts["url"]
    assert entries["city_boundary.parquet"]["feature_count"] == 1
    assert entries["city_boundary.parquet"]["license"] == "CC BY-SA 4.0"


def test_build_keeps_other_manifest_entries(tmp_path, wfs):
    other = manifest.Entry(
        file="shapes.parquet",
        source="SPTrans GTFS",
        url="https://example.org",
        date="2026-12-16",
        license="terms",
        crs="EPSG:31983",
        feature_count=3,
    )
    manifest.update(tmp_path / manifest.FILE_NAME, [other])

    geosampa.build(tmp_path, download_date=DATE, transport=wfs.transport())

    assert "shapes.parquet" in manifest.read(tmp_path / manifest.FILE_NAME)


def test_build_twice_gives_same_bytes(tmp_path, wfs):
    first, second = tmp_path / "a", tmp_path / "b"
    geosampa.build(first, download_date=DATE, transport=wfs.transport())
    geosampa.build(second, download_date=DATE, transport=wfs.transport())

    for path in sorted(first.iterdir()):
        assert path.read_bytes() == (second / path.name).read_bytes()


def test_cli_reference_geosampa(tmp_path, wfs, monkeypatch):
    monkeypatch.setattr(geosampa, "DEFAULT_TRANSPORT", wfs.transport())
    monkeypatch.setattr(validate, "EXPECTED_SUBPREFECTURES", 2)
    monkeypatch.setattr(validate, "EXPECTED_DISTRICTS", 3)

    result = typer.testing.CliRunner().invoke(
        cli.app,
        [
            "reference",
            "geosampa",
            "--out-dir",
            str(tmp_path),
            "--date",
            "2026-12-17",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "2 subprefectures" in result.output
    assert "3 districts" in result.output
    assert "2 corridors" in result.output
    assert (tmp_path / "city_boundary.parquet").exists()
    entries = manifest.read(tmp_path / manifest.FILE_NAME)
    assert entries["corridors.parquet"]["date"] == "2026-12-17"
