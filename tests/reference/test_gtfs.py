"""Tests for reading route directions and shapes from the GTFS zip.

The mini GTFS in ``tests/fixtures/gtfs_mini/`` was designed in EPSG:31983
and converted to WGS84 with 8 decimals, so the shape lengths are known:

- ``1012-10`` direction 0, shape ``1001``: 1000 m east, then 500 m north.
- ``1012-10`` direction 1, shape ``1002``: the same path reversed.
- ``8000-10`` circular, shape ``2001``: 2000 m east, around a 500 m block
  and back west on the same street, 5000 m in all.
"""

import json
import pathlib
import zipfile

import geopandas as gpd
import pyarrow.parquet as pq
import pytest
import typer.testing

from peabiru import cli
from peabiru.reference import gtfs
from peabiru.reference import manifest

FIXTURE = pathlib.Path(__file__).parent.parent / "fixtures" / "gtfs_mini"
LENGTH_TOLERANCE_M = 0.05


def _zip_fixture(
    path: pathlib.Path, replace: dict[str, str] | None = None
) -> pathlib.Path:
    """Zips the mini GTFS, optionally replacing some files' contents."""
    replace = replace or {}
    with zipfile.ZipFile(path, "w") as archive:
        for txt in sorted(FIXTURE.glob("*.txt")):
            content = replace.get(txt.name, txt.read_text(encoding="utf-8"))
            archive.writestr(txt.name, content)
    return path


@pytest.fixture
def gtfs_zip(tmp_path: pathlib.Path) -> pathlib.Path:
    return _zip_fixture(tmp_path / "2026-12-17.zip")


def test_read_shapes_one_linestring_per_shape(gtfs_zip):
    shapes, _ = gtfs.read_shapes(gtfs_zip)

    assert list(shapes["shape_id"]) == ["1001", "1002", "2001"]
    assert set(shapes.geom_type) == {"LineString"}
    assert shapes.crs.to_epsg() == 31983


def test_read_shapes_known_lengths(gtfs_zip):
    shapes = gtfs.read_shapes(gtfs_zip)[0].set_index("shape_id")

    expected = {"1001": 1500.0, "1002": 1500.0, "2001": 5000.0}
    for shape_id, length_m in expected.items():
        assert shapes.loc[shape_id, "length_m"] == pytest.approx(
            length_m, abs=LENGTH_TOLERANCE_M
        )
        assert shapes.loc[shape_id, "geometry"].length == pytest.approx(
            length_m, abs=LENGTH_TOLERANCE_M
        )


def test_read_shapes_orders_points_by_sequence(gtfs_zip):
    # Rows of shape 1001 are stored backwards in shapes.txt.
    shapes = gtfs.read_shapes(gtfs_zip)[0].set_index("shape_id")

    first, *_, last = shapes.loc["1001", "geometry"].coords
    assert first == pytest.approx((333000, 7394000), abs=0.05)
    assert last == pytest.approx((334000, 7394500), abs=0.05)


def test_read_shapes_keeps_circular_shape_closed(gtfs_zip):
    shapes = gtfs.read_shapes(gtfs_zip)[0].set_index("shape_id")

    line = shapes.loc["2001", "geometry"]
    assert len(line.coords) == 6
    assert line.coords[0] == pytest.approx(line.coords[-1])


def test_read_route_directions(gtfs_zip):
    route_directions, issues = gtfs.read_route_directions(gtfs_zip)

    assert route_directions.to_dict("records") == [
        {
            "route_id": "1012-10",
            "direction_id": 0,
            "shape_id": "1001",
            "headsign": "Terminal C",
            "route_long_name": "Terminal A - Terminal C",
        },
        {
            "route_id": "1012-10",
            "direction_id": 1,
            "shape_id": "1002",
            "headsign": "Terminal A",
            "route_long_name": "Terminal A - Terminal C",
        },
        {
            "route_id": "8000-10",
            "direction_id": 0,
            "shape_id": "2001",
            "headsign": "Terminal Circular",
            "route_long_name": "Terminal Circular",
        },
    ]
    assert issues == []


def test_route_direction_without_shape_is_kept_and_listed(tmp_path):
    trips = (FIXTURE / "trips.txt").read_text(encoding="utf-8")
    trips = trips.replace('"Terminal A",1,1002', '"Terminal A",1,')
    gtfs_zip = _zip_fixture(tmp_path / "g.zip", {"trips.txt": trips})

    route_directions, issues = gtfs.read_route_directions(gtfs_zip)

    row = route_directions.iloc[1]
    assert (row["route_id"], row["direction_id"]) == ("1012-10", 1)
    assert row["shape_id"] is None
    assert issues == ["route direction 1012-10/1 has no shape"]


def test_route_without_a_name_is_kept_and_listed(tmp_path):
    routes = (FIXTURE / "routes.txt").read_text(encoding="utf-8")
    routes = routes.replace("8000-10", "9999-10")
    gtfs_zip = _zip_fixture(tmp_path / "g.zip", {"routes.txt": routes})

    route_directions, issues = gtfs.read_route_directions(gtfs_zip)

    names = dict(
        zip(
            route_directions["route_id"],
            route_directions["route_long_name"],
            strict=True,
        )
    )
    assert names == {"1012-10": "Terminal A - Terminal C", "8000-10": None}
    assert issues == ["route 8000-10 has no name in routes.txt"]


def test_route_direction_with_two_shapes_takes_most_trips(tmp_path):
    trips = (FIXTURE / "trips.txt").read_text(encoding="utf-8")
    trips += (
        '"8000-10","USD","8000-10-0b","Terminal Circular",0,1001\n'
        '"8000-10","USD","8000-10-0c","Terminal Circular",0,2001\n'
    )
    gtfs_zip = _zip_fixture(tmp_path / "g.zip", {"trips.txt": trips})

    route_directions, issues = gtfs.read_route_directions(gtfs_zip)

    assert list(route_directions["shape_id"]) == ["1001", "1002", "2001"]
    assert issues == [
        "route direction 8000-10/0 has 2 shapes (1001, 2001); using 2001"
    ]


def test_build_writes_geoparquet_and_manifest(gtfs_zip, tmp_path):
    out_dir = tmp_path / "reference"

    result = gtfs.build(gtfs_zip, out_dir, feed_date="2026-12-17")

    shapes = gpd.read_parquet(out_dir / "shapes.parquet")
    assert shapes.crs.to_epsg() == 31983
    assert len(shapes) == 3
    route_directions = pq.read_table(
        out_dir / "route_directions.parquet"
    ).to_pandas()
    assert len(route_directions) == 3
    assert list(route_directions["route_long_name"]) == [
        "Terminal A - Terminal C",
        "Terminal A - Terminal C",
        "Terminal Circular",
    ]
    assert result.issues == []

    entries = json.loads((out_dir / "manifest.json").read_text())["files"]
    assert set(entries) == {"route_directions.parquet", "shapes.parquet"}
    shapes_entry = entries["shapes.parquet"]
    assert shapes_entry["feature_count"] == 3
    assert shapes_entry["crs"] == "EPSG:31983"
    assert shapes_entry["date"] == "2026-12-17"
    assert shapes_entry["source"] == gtfs.SOURCE
    assert shapes_entry["license"] == gtfs.LICENSE
    assert shapes_entry["input_file"] == "2026-12-17.zip"
    assert entries["route_directions.parquet"]["feature_count"] == 3


def test_build_twice_gives_identical_files(gtfs_zip, tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"

    gtfs.build(gtfs_zip, first, feed_date="2026-12-17")
    gtfs.build(gtfs_zip, second, feed_date="2026-12-17")

    for name in ("shapes.parquet", "route_directions.parquet", "manifest.json"):
        assert (first / name).read_bytes() == (second / name).read_bytes()


def test_manifest_update_keeps_other_files(tmp_path):
    path = tmp_path / "manifest.json"
    other = manifest.Entry(
        file="subprefectures.parquet",
        source="GeoSampa",
        url="https://example.org/wfs",
        date="2026-12-16",
        license="CC BY-SA 4.0",
        crs="EPSG:31983",
        feature_count=32,
    )
    manifest.update(path, [other])

    gtfs.build(_zip_fixture(tmp_path / "2026-12-17.zip"), tmp_path)

    files = json.loads(path.read_text())["files"]
    assert files["subprefectures.parquet"]["feature_count"] == 32
    assert "shapes.parquet" in files


def test_feed_date_from_file_name(tmp_path):
    assert gtfs.feed_date_from_path(tmp_path / "2026-12-17.zip") == "2026-12-17"
    assert gtfs.feed_date_from_path(tmp_path / "gtfs.zip") is None


def test_cli_reference_gtfs(gtfs_zip, tmp_path):
    out_dir = tmp_path / "out"

    result = typer.testing.CliRunner().invoke(
        cli.app,
        ["reference", "gtfs", str(gtfs_zip), "--out-dir", str(out_dir)],
    )

    assert result.exit_code == 0, result.output
    assert "3 shapes" in result.output
    assert "3 route directions" in result.output
    assert (out_dir / "shapes.parquet").exists()


def test_cli_reference_gtfs_needs_date(tmp_path):
    gtfs_zip = _zip_fixture(tmp_path / "gtfs.zip")

    result = typer.testing.CliRunner().invoke(
        cli.app,
        ["reference", "gtfs", str(gtfs_zip), "--out-dir", str(tmp_path)],
    )

    assert result.exit_code != 0
    assert "--date" in result.output


def test_shape_with_single_point_is_left_out_and_listed(tmp_path):
    shapes_txt = (FIXTURE / "shapes.txt").read_text(encoding="utf-8")
    shapes_txt += "3001,-23.55,-46.63,1,0\n"
    gtfs_zip = _zip_fixture(tmp_path / "g.zip", {"shapes.txt": shapes_txt})

    shapes, issues = gtfs.read_shapes(gtfs_zip)

    assert list(shapes["shape_id"]) == ["1001", "1002", "2001"]
    assert issues == ["shape 3001 has a single point"]
