"""Tests for the checks that run at the end of the reference commands.

The unit tests build tiny layers in EPSG:31983 by hand: two 2 km x 2 km
subprefectures side by side (x 0 to 2000 and 2000 to 4000). The expected
counts come in as parameters, since the mini layers do not have 32
subprefectures. The last tests run both commands end to end on the mini
GTFS and the mini GeoSampa fixtures.
"""

import json
import pathlib
import zipfile

import geopandas as gpd
import httpx
import pytest
import shapely
import typer.testing

from peabiru import cli
from peabiru.reference import geosampa
from peabiru.reference import validate

FIXTURES = pathlib.Path(__file__).parent.parent / "fixtures"
CRS = "EPSG:31983"


def _layer(rows: list[dict]) -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(rows, geometry="geometry", crs=CRS)


@pytest.fixture
def subprefectures() -> gpd.GeoDataFrame:
    return _layer(
        [
            {"cd_identificador_subprefeitura": 1,
             "geometry": shapely.box(0, 0, 2000, 2000)},
            {"cd_identificador_subprefeitura": 2,
             "geometry": shapely.box(2000, 0, 4000, 2000)},
        ]
    )  # fmt: skip


def _districts(*rows: tuple[str, int, shapely.Geometry]) -> gpd.GeoDataFrame:
    return _layer(
        [
            {"nm_distrito_municipal": name,
             "cd_identificador_subprefeitura": code,
             "geometry": geometry}
            for name, code, geometry in rows
        ]
    )  # fmt: skip


@pytest.fixture
def districts() -> gpd.GeoDataFrame:
    return _districts(
        ("A", 1, shapely.box(0, 0, 1000, 2000)),
        ("B", 1, shapely.box(1000, 0, 2000, 2000)),
        ("C", 2, shapely.box(2000, 0, 4000, 2000)),
    )


def _check(subprefectures, districts, n_sub=2, n_dist=3):
    return validate.check_districts(
        subprefectures,
        districts,
        expected_subprefectures=n_sub,
        expected_districts=n_dist,
    )


def test_layers_that_match_pass(subprefectures, districts):
    assert _check(subprefectures, districts) == []


def test_wrong_counts_are_listed(subprefectures, districts):
    failures = _check(subprefectures, districts, n_sub=32, n_dist=96)

    assert "2 subprefectures, expected 32" in failures
    assert "3 districts, expected 96" in failures


def test_district_over_two_subprefectures_fails(subprefectures):
    districts = _districts(("MEIO", 1, shapely.box(1000, 0, 3000, 2000)))

    failures = _check(subprefectures, districts, n_dist=1)

    assert len(failures) == 1
    assert "MEIO" in failures[0]
    assert "no single subprefecture" in failures[0]


def test_thin_overlap_with_neighbour_is_tolerated(subprefectures):
    # 10 cm into the neighbour along a 2 km edge: a digitising sliver.
    districts = _districts(("B", 1, shapely.box(1000, 0, 2000.1, 2000)))

    assert _check(subprefectures, districts, n_dist=1) == []


def test_district_whose_code_disagrees_with_geometry_fails(subprefectures):
    districts = _districts(("C", 1, shapely.box(2000, 0, 4000, 2000)))

    failures = _check(subprefectures, districts, n_dist=1)

    assert failures == [
        "district C has subprefecture code 1 but lies in subprefecture 2"
    ]


def test_district_with_unknown_code_fails(subprefectures):
    districts = _districts(("A", 9, shapely.box(0, 0, 1000, 2000)))

    failures = _check(subprefectures, districts, n_dist=1)

    assert "district A has subprefecture code 9, not in subprefectures" in (
        failures
    )


def test_city_boundary_without_holes_passes():
    boundary = _layer([{"geometry": shapely.box(0, 0, 4000, 2000)}])

    assert validate.check_city_boundary(boundary) == []


def test_city_boundary_with_a_hole_fails():
    hole = shapely.box(1000, 500, 1500, 1000)
    geometry = shapely.box(0, 0, 4000, 2000).difference(hole)
    boundary = _layer([{"geometry": geometry}])

    failures = validate.check_city_boundary(boundary)

    assert failures == ["city boundary has 1 hole (largest 250000 m²)"]


def test_city_boundary_must_be_one_row():
    boundary = _layer(
        [{"geometry": shapely.box(0, 0, 1, 1)},
         {"geometry": shapely.box(2, 2, 3, 3)}]
    )  # fmt: skip

    assert validate.check_city_boundary(boundary) == [
        "city boundary has 2 rows, expected 1"
    ]


def test_city_boundary_fills_gaps_between_subprefectures():
    # A 20 cm gap along the shared edge, the kind GeoSampa has.
    subprefectures = _layer(
        [{"geometry": shapely.box(0, 0, 2000, 2000)},
         {"geometry": shapely.box(2000.2, 0, 4000, 2000)},
         {"geometry": shapely.box(0, 2000, 4000, 3000)},
         {"geometry": shapely.box(0, -1000, 4000, 0)}]
    )  # fmt: skip

    boundary = geosampa.city_boundary(subprefectures)

    geometry = boundary.geometry.iloc[0]
    assert geometry.geom_type == "Polygon"
    assert len(geometry.interiors) == 0
    assert validate.check_city_boundary(boundary) == []


def test_city_boundary_keeps_a_real_hole():
    ring = shapely.box(0, 0, 4000, 4000).difference(
        shapely.box(1000, 1000, 2000, 2000)
    )
    subprefectures = _layer([{"geometry": ring}])

    boundary = geosampa.city_boundary(subprefectures)

    assert len(boundary.geometry.iloc[0].interiors) == 1
    assert validate.check_city_boundary(boundary) != []


def _shapes(lengths: dict[str, float]) -> gpd.GeoDataFrame:
    return _layer(
        [
            {"shape_id": shape_id, "length_m": length,
             "geometry": shapely.LineString([(0, 0), (length, 0)])}
            for shape_id, length in lengths.items()
        ]
    )  # fmt: skip


def test_plausible_shapes_pass():
    assert validate.check_shapes(_shapes({"1": 5000.0, "2": 100_000.0})) == []


def test_zero_and_too_long_shapes_are_listed():
    shapes = _shapes({"ok": 5000.0, "zero": 0.0, "long": 100_001.0})

    failures = validate.check_shapes(shapes)

    assert failures == [
        "shape zero has length 0 m",
        "shape long is 100001 m long, over 100000 m",
    ]


# End to end: both commands, on the fixtures, through the CLI.


def _fake_wfs(request: httpx.Request) -> httpx.Response:
    layer = request.url.params["typeNames"].removeprefix("geoportal:")
    answer = json.loads(
        (FIXTURES / "geosampa_mini" / f"{layer}.json").read_text("utf-8")
    )
    start = int(request.url.params.get("startIndex", 0))
    count = int(request.url.params.get("count", 30000))
    answer["features"] = answer["features"][start : start + count]
    return httpx.Response(200, json=answer)


@pytest.fixture
def mini_world(tmp_path, monkeypatch) -> pathlib.Path:
    """Mock WFS, mini expected counts, and the mini GTFS zipped."""
    monkeypatch.setattr(
        geosampa, "DEFAULT_TRANSPORT", httpx.MockTransport(_fake_wfs)
    )
    monkeypatch.setattr(validate, "EXPECTED_SUBPREFECTURES", 2)
    monkeypatch.setattr(validate, "EXPECTED_DISTRICTS", 3)
    zip_path = tmp_path / "2026-12-17.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        for txt in sorted((FIXTURES / "gtfs_mini").glob("*.txt")):
            archive.writestr(txt.name, txt.read_text(encoding="utf-8"))
    return zip_path


def _run_both(zip_path: pathlib.Path, out_dir: pathlib.Path) -> None:
    runner = typer.testing.CliRunner()
    for args in (
        ["reference", "gtfs", str(zip_path)],
        ["reference", "geosampa", "--date", "2026-12-17"],
    ):
        result = runner.invoke(cli.app, [*args, "--out-dir", str(out_dir)])
        assert result.exit_code == 0, result.output


def test_both_commands_twice_give_identical_files(tmp_path, mini_world):
    first, second = tmp_path / "a", tmp_path / "b"
    _run_both(mini_world, first)
    _run_both(mini_world, second)
    _run_both(mini_world, second)

    names = sorted(path.name for path in first.iterdir())
    assert names == sorted(path.name for path in second.iterdir())
    assert len(names) == 9
    for name in names:
        assert (first / name).read_bytes() == (second / name).read_bytes()


def test_geosampa_command_fails_and_lists_failures(
    tmp_path, mini_world, monkeypatch
):
    monkeypatch.setattr(validate, "EXPECTED_SUBPREFECTURES", 32)

    result = typer.testing.CliRunner().invoke(
        cli.app,
        ["reference", "geosampa", "--date", "2026-12-17",
         "--out-dir", str(tmp_path / "out")],
    )  # fmt: skip

    assert result.exit_code == 1
    assert "2 subprefectures, expected 32" in result.output


def test_gtfs_command_fails_on_implausible_shape(
    tmp_path, mini_world, monkeypatch
):
    monkeypatch.setattr(validate, "MAX_SHAPE_LENGTH_M", 1000.0)

    result = typer.testing.CliRunner().invoke(
        cli.app,
        ["reference", "gtfs", str(mini_world),
         "--out-dir", str(tmp_path / "out")],
    )  # fmt: skip

    assert result.exit_code == 1
    assert "shape 2001 is 5000 m long, over 1000 m" in result.output
