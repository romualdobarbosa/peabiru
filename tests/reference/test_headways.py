"""Tests for the scheduled headways read from ``frequencies.txt``.

In the mini GTFS, ``1012-10`` direction 0 and ``8000-10`` direction 0 have
two bands each, and ``1012-10`` direction 1 has no frequencies on purpose.
"""

import json
import pathlib
import zipfile

import pyarrow.parquet as pq
import pytest
import typer.testing

from peabiru import cli
from peabiru.reference import headways

FIXTURE = pathlib.Path(__file__).parent.parent / "fixtures" / "gtfs_mini"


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


def _with_lines(name: str, *lines: str) -> str:
    return (FIXTURE / name).read_text(encoding="utf-8") + "".join(
        f"{line}\n" for line in lines
    )


@pytest.fixture
def gtfs_zip(tmp_path: pathlib.Path) -> pathlib.Path:
    return _zip_fixture(tmp_path / "2026-12-17.zip")


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("00:00:00", 0),
        ("04:00:00", 4 * 3600),
        ("4:05:09", 4 * 3600 + 5 * 60 + 9),
        ("24:00:00", 24 * 3600),
        ("25:30:00", 25 * 3600 + 30 * 60),
    ],
)
def test_parse_gtfs_time(text, seconds):
    assert headways.parse_gtfs_time(text) == seconds


@pytest.mark.parametrize("text", ["", "04:00", "4h", "04:60:00", "-1:00:00"])
def test_parse_gtfs_time_rejects_bad_values(text):
    with pytest.raises(ValueError, match="time"):
        headways.parse_gtfs_time(text)


def test_read_scheduled_headways(gtfs_zip):
    table, issues = headways.read_scheduled_headways(gtfs_zip)

    assert table.to_dict("records") == [
        {
            "route_id": "1012-10",
            "direction_id": 0,
            "start_secs": 4 * 3600,
            "end_secs": 9 * 3600,
            "headway_secs": 600,
        },
        {
            "route_id": "1012-10",
            "direction_id": 0,
            "start_secs": 9 * 3600,
            "end_secs": 24 * 3600,
            "headway_secs": 900,
        },
        {
            "route_id": "8000-10",
            "direction_id": 0,
            "start_secs": 5 * 3600,
            "end_secs": 10 * 3600,
            "headway_secs": 1200,
        },
        {
            "route_id": "8000-10",
            "direction_id": 0,
            "start_secs": 10 * 3600,
            "end_secs": 23 * 3600,
            "headway_secs": 1800,
        },
    ]
    assert issues == ["route direction 1012-10/1 has no frequencies"]


def test_band_past_midnight_keeps_service_day_seconds(tmp_path):
    frequencies = _with_lines(
        "frequencies.txt", '"1012-10-1","23:00:00","25:30:00",1200'
    )
    gtfs_zip = _zip_fixture(
        tmp_path / "g.zip", {"frequencies.txt": frequencies}
    )

    table, issues = headways.read_scheduled_headways(gtfs_zip)

    row = table[table["direction_id"] == 1].iloc[0]
    assert (row["start_secs"], row["end_secs"]) == (23 * 3600, 91800)
    assert issues == []


def test_rows_are_sorted_whatever_the_file_order(tmp_path):
    lines = (FIXTURE / "frequencies.txt").read_text(encoding="utf-8")
    header, *rows = lines.splitlines()
    shuffled = "\n".join([header, *reversed(rows)]) + "\n"
    gtfs_zip = _zip_fixture(tmp_path / "g.zip", {"frequencies.txt": shuffled})

    table, _ = headways.read_scheduled_headways(gtfs_zip)

    assert list(table["start_secs"]) == [
        4 * 3600,
        9 * 3600,
        5 * 3600,
        10 * 3600,
    ]


def test_route_direction_with_two_trips_takes_most_bands(tmp_path):
    # A second trip of 8000-10/0 with one band: the trip with two bands wins,
    # and the other one is listed, so bands never overlap.
    trips = _with_lines(
        "trips.txt", '"8000-10","USD","8000-10-0b","Terminal Circular",0,2001'
    )
    frequencies = _with_lines(
        "frequencies.txt", '"8000-10-0b","06:00:00","08:00:00",300'
    )
    gtfs_zip = _zip_fixture(
        tmp_path / "g.zip",
        {"trips.txt": trips, "frequencies.txt": frequencies},
    )

    table, issues = headways.read_scheduled_headways(gtfs_zip)

    circular = table[table["route_id"] == "8000-10"]
    assert list(circular["headway_secs"]) == [1200, 1800]
    assert issues == [
        "route direction 1012-10/1 has no frequencies",
        "route direction 8000-10/0 has frequencies in 2 trips "
        "(8000-10-0, 8000-10-0b); using 8000-10-0",
    ]


def test_tie_between_trips_goes_to_smallest_trip_id(tmp_path):
    trips = _with_lines(
        "trips.txt", '"1012-10","USD","1012-10-1a","Terminal A",1,1002'
    )
    frequencies = _with_lines(
        "frequencies.txt",
        '"1012-10-1a","05:00:00","06:00:00",700',
        '"1012-10-1","05:00:00","06:00:00",500',
    )
    gtfs_zip = _zip_fixture(
        tmp_path / "g.zip",
        {"trips.txt": trips, "frequencies.txt": frequencies},
    )

    table, issues = headways.read_scheduled_headways(gtfs_zip)

    assert list(table[table["direction_id"] == 1]["headway_secs"]) == [500]
    assert issues == [
        "route direction 1012-10/1 has frequencies in 2 trips "
        "(1012-10-1, 1012-10-1a); using 1012-10-1",
    ]


def test_frequency_of_unknown_trip_is_listed(tmp_path):
    frequencies = _with_lines(
        "frequencies.txt", '"9999-10-0","05:00:00","06:00:00",600'
    )
    gtfs_zip = _zip_fixture(
        tmp_path / "g.zip", {"frequencies.txt": frequencies}
    )

    table, issues = headways.read_scheduled_headways(gtfs_zip)

    assert len(table) == 4
    assert "frequencies of trip 9999-10-0, missing from trips.txt" in issues


def test_gtfs_without_frequencies_lists_every_route_direction(tmp_path):
    gtfs_zip = tmp_path / "g.zip"
    with zipfile.ZipFile(gtfs_zip, "w") as archive:
        for txt in sorted(FIXTURE.glob("*.txt")):
            if txt.name != "frequencies.txt":
                archive.write(txt, txt.name)

    table, issues = headways.read_scheduled_headways(gtfs_zip)

    assert len(table) == 0
    assert issues == [
        "route direction 1012-10/0 has no frequencies",
        "route direction 1012-10/1 has no frequencies",
        "route direction 8000-10/0 has no frequencies",
    ]


def test_build_writes_parquet_and_manifest(gtfs_zip, tmp_path):
    out_dir = tmp_path / "reference"

    result = headways.build(gtfs_zip, out_dir, feed_date="2026-12-17")

    table = pq.read_table(out_dir / "scheduled_headways.parquet")
    assert table.column_names == [
        "route_id",
        "direction_id",
        "start_secs",
        "end_secs",
        "headway_secs",
    ]
    assert table.num_rows == 4
    assert result.scheduled_headways == 4
    assert result.issues == ["route direction 1012-10/1 has no frequencies"]

    entries = json.loads((out_dir / "manifest.json").read_text())["files"]
    entry = entries["scheduled_headways.parquet"]
    assert entry["feature_count"] == 4
    assert entry["crs"] is None
    assert entry["date"] == "2026-12-17"
    assert entry["input_file"] == "2026-12-17.zip"


def test_build_twice_gives_identical_files(gtfs_zip, tmp_path):
    headways.build(gtfs_zip, tmp_path / "a", feed_date="2026-12-17")
    headways.build(gtfs_zip, tmp_path / "b", feed_date="2026-12-17")

    for name in ("scheduled_headways.parquet", "manifest.json"):
        assert (tmp_path / "a" / name).read_bytes() == (
            tmp_path / "b" / name
        ).read_bytes()


def test_cli_reference_gtfs_writes_headways(gtfs_zip, tmp_path):
    out_dir = tmp_path / "out"

    result = typer.testing.CliRunner().invoke(
        cli.app,
        ["reference", "gtfs", str(gtfs_zip), "--out-dir", str(out_dir)],
    )

    assert result.exit_code == 0, result.output
    assert "4 scheduled headways" in result.output
    assert "route direction 1012-10/1 has no frequencies" in result.output
    assert (out_dir / "scheduled_headways.parquet").exists()
    entries = json.loads((out_dir / "manifest.json").read_text())["files"]
    assert "scheduled_headways.parquet" in entries
