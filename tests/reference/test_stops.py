"""Tests for the stops of each route direction and their distance along route.

Stops in the mini GTFS, in EPSG:31983 (see ``test_gtfs.py`` for the shapes):

- ``1012-10``: stop 100 is 10 m off the start of shape 1001, 101 is 10 m
  past its corner (1000 m) and 102 is 10 m past its end (1500 m). Direction
  1 visits them backwards on the reversed shape 1002.
- ``8000-10`` circular: 200 sits at the start and is visited first and last
  (0 m and 5000 m). 201 and 203 are on opposite sides of the street that the
  shape uses both ways, 201 on the way out (1000 m) and 203 on the way back
  (4000 m). Both are 10 m from the street, so the nearest point alone cannot
  tell 1000 m from 4000 m for either of them. 202 is at the block corner
  (2500 m).
"""

import json
import pathlib
import zipfile

import geopandas as gpd
import numpy as np
import pytest
import shapely
import typer.testing

from peabiru import cli
from peabiru.reference import gtfs
from peabiru.reference import stops

FIXTURE = pathlib.Path(__file__).parent.parent / "fixtures" / "gtfs_mini"
TOLERANCE_M = 0.05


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


def _read(zip_path: pathlib.Path, **kwargs) -> tuple[gpd.GeoDataFrame, list]:
    shapes, _ = gtfs.read_shapes(zip_path)
    route_directions, _ = gtfs.read_route_directions(zip_path)
    return stops.read_stops(zip_path, shapes, route_directions, **kwargs)


def _rows(table: gpd.GeoDataFrame, route_id: str, direction_id: int):
    selected = table[
        (table["route_id"] == route_id)
        & (table["direction_id"] == direction_id)
    ]
    return selected.sort_values("stop_sequence")


def test_columns_and_crs(gtfs_zip):
    table, _ = _read(gtfs_zip)

    assert list(table.columns) == [
        "route_id",
        "direction_id",
        "stop_sequence",
        "stop_id",
        "stop_name",
        "distance_along_m",
        "distance_from_shape_m",
        "geometry",
    ]
    assert table.crs.to_epsg() == 31983
    assert set(table.geom_type) == {"Point"}
    assert len(table) == 3 + 3 + 5


@pytest.mark.parametrize(
    ("route_id", "direction_id", "expected"),
    [
        ("1012-10", 0, [("100", 0), ("101", 1000), ("102", 1500)]),
        ("1012-10", 1, [("102", 0), ("101", 500), ("100", 1500)]),
        (
            "8000-10",
            0,
            [
                ("200", 0),
                ("201", 1000),
                ("202", 2500),
                ("203", 4000),
                ("200", 5000),
            ],
        ),
    ],
)
def test_distance_along_route_follows_stop_sequence(
    gtfs_zip, route_id, direction_id, expected
):
    table, _ = _read(gtfs_zip)

    rows = _rows(table, route_id, direction_id)
    assert list(rows["stop_id"]) == [stop_id for stop_id, _ in expected]
    assert list(rows["stop_sequence"]) == list(range(1, len(expected) + 1))
    for got, (_, want) in zip(rows["distance_along_m"], expected, strict=True):
        assert got == pytest.approx(want, abs=TOLERANCE_M)


def test_distance_grows_in_every_route_direction(gtfs_zip):
    table, _ = _read(gtfs_zip)

    for _, group in table.groupby(["route_id", "direction_id"]):
        distances = group.sort_values("stop_sequence")["distance_along_m"]
        assert distances.is_monotonic_increasing
        assert distances.is_unique


def test_distance_from_shape_and_point_geometry(gtfs_zip):
    table, issues = _read(gtfs_zip)

    assert table["distance_from_shape_m"].to_numpy() == pytest.approx(
        [10.0] * len(table), abs=TOLERANCE_M
    )
    stop = _rows(table, "8000-10", 0).iloc[3]
    assert stop["stop_name"] == "Street inbound"
    assert (stop.geometry.x, stop.geometry.y) == pytest.approx(
        (331000, 7390010), abs=TOLERANCE_M
    )
    assert issues == []


def test_stops_far_from_shape_are_kept_and_listed(gtfs_zip):
    table, issues = _read(gtfs_zip, max_distance_from_shape_m=5.0)

    assert len(table) == 11
    assert len(issues) == 11
    assert issues[0] == (
        "stop 100 (sequence 1) of route direction 1012-10/0 is 10.0 m "
        "from its shape 1001, over the 5.0 m limit"
    )


def test_stop_far_away_is_listed_with_default_limit(tmp_path):
    stops_txt = (FIXTURE / "stops.txt").read_text(encoding="utf-8")
    # Moves stop 202 about 200 m north of the block corner.
    stops_txt = stops_txt.replace("-23.58728166", "-23.58547")
    gtfs_zip = _zip_fixture(tmp_path / "g.zip", {"stops.txt": stops_txt})

    table, issues = _read(gtfs_zip)

    assert len(table) == 11
    assert len(issues) == 1
    assert issues[0].startswith(
        "stop 202 (sequence 3) of route direction 8000-10/0 is "
    )
    rows = _rows(table, "8000-10", 0)
    assert rows["distance_along_m"].is_monotonic_increasing


def test_route_direction_without_shape_is_listed(tmp_path):
    trips = (FIXTURE / "trips.txt").read_text(encoding="utf-8")
    trips = trips.replace('"Terminal A",1,1002', '"Terminal A",1,')
    gtfs_zip = _zip_fixture(tmp_path / "g.zip", {"trips.txt": trips})

    table, issues = _read(gtfs_zip)

    assert len(_rows(table, "1012-10", 1)) == 0
    assert issues == [
        "route direction 1012-10/1 has no shape; its stops are left out"
    ]


def test_stop_missing_from_stops_txt_is_listed(tmp_path):
    stop_times = (FIXTURE / "stop_times.txt").read_text(encoding="utf-8")
    stop_times = stop_times.replace('"05:08:00",202,3', '"05:08:00",999,3')
    gtfs_zip = _zip_fixture(tmp_path / "g.zip", {"stop_times.txt": stop_times})

    table, issues = _read(gtfs_zip)

    assert list(_rows(table, "8000-10", 0)["stop_id"]) == [
        "200",
        "201",
        "203",
        "200",
    ]
    assert issues == [
        "stop 999 of route direction 8000-10/0 is missing from stops.txt"
    ]


def test_trip_with_most_stops_wins(tmp_path):
    trips = (FIXTURE / "trips.txt").read_text(encoding="utf-8")
    trips += '"8000-10","USD","8000-10-0a","Terminal Circular",0,2001\n'
    stop_times = (FIXTURE / "stop_times.txt").read_text(encoding="utf-8")
    stop_times += (
        '"8000-10-0a","06:00:00","06:00:00",200,1\n'
        '"8000-10-0a","06:10:00","06:10:00",202,2\n'
    )
    gtfs_zip = _zip_fixture(
        tmp_path / "g.zip",
        {"trips.txt": trips, "stop_times.txt": stop_times},
    )

    table, _ = _read(gtfs_zip)

    assert len(_rows(table, "8000-10", 0)) == 5


def test_build_writes_geoparquet_and_manifest(gtfs_zip, tmp_path):
    out_dir = tmp_path / "reference"
    gtfs.build(gtfs_zip, out_dir, feed_date="2026-12-17")

    result = stops.build(gtfs_zip, out_dir, feed_date="2026-12-17")

    table = gpd.read_parquet(out_dir / "stops.parquet")
    assert table.crs.to_epsg() == 31983
    assert len(table) == result.stops == 11
    assert result.issues == []
    entries = json.loads((out_dir / "manifest.json").read_text())["files"]
    entry = entries["stops.parquet"]
    assert entry["feature_count"] == 11
    assert entry["crs"] == "EPSG:31983"
    assert entry["source"] == gtfs.SOURCE
    assert entry["date"] == "2026-12-17"
    assert entry["input_file"] == "2026-12-17.zip"
    assert "shapes.parquet" in entries


def test_build_twice_gives_identical_files(gtfs_zip, tmp_path):
    outputs = []
    for name in ("first", "second"):
        out_dir = tmp_path / name
        gtfs.build(gtfs_zip, out_dir, feed_date="2026-12-17")
        stops.build(gtfs_zip, out_dir, feed_date="2026-12-17")
        outputs.append(out_dir)

    for name in ("stops.parquet", "manifest.json"):
        assert (outputs[0] / name).read_bytes() == (
            outputs[1] / name
        ).read_bytes()


def test_cli_reference_gtfs_writes_stops_and_lists_far_ones(tmp_path):
    stops_txt = (FIXTURE / "stops.txt").read_text(encoding="utf-8")
    stops_txt = stops_txt.replace("-23.58728166", "-23.58547")
    gtfs_zip = _zip_fixture(
        tmp_path / "2026-12-17.zip", {"stops.txt": stops_txt}
    )
    out_dir = tmp_path / "out"

    result = typer.testing.CliRunner().invoke(
        cli.app,
        ["reference", "gtfs", str(gtfs_zip), "--out-dir", str(out_dir)],
    )

    assert result.exit_code == 0, result.output
    assert "11 stops" in result.output
    assert "stop 202 (sequence 3) of route direction 8000-10/0" in (
        result.output
    )
    assert (out_dir / "stops.parquet").exists()


def test_locate_along_never_goes_backwards_on_reversed_stops():
    line = shapely.LineString([(0, 0), (1000, 0)])
    points = np.array([[900.0, 5.0], [100.0, 5.0]])

    along, from_shape = stops.locate_along(line, points)

    assert along[0] <= along[1]
    assert from_shape.max() > stops.MAX_STOP_DISTANCE_FROM_SHAPE_M
