"""Tests for staging an export: checks, projection and parts by vehicle."""

import datetime as dt
import gzip
import hashlib
import json
import pathlib
import re
from typing import Any

from bson import json_util
import pandas as pd
import pyarrow.parquet as pq
import pytest

from peabiru.collector import export
from peabiru.collector import models
from peabiru.collector import store
from peabiru.reference import manifest
from peabiru.silver import settings
from peabiru.silver import stage

RUN_ID = "amostra-2026-12-18"
DAY = "2026-12-18"
START = dt.datetime(2026, 12, 18, 16, 13, 54, tzinfo=dt.UTC)
SPEC = pathlib.Path(__file__).parents[2] / "docs" / "spec" / "SPEC-silver.md"
COLUMNS = [
    "reading_id",
    "vehicle_id",
    "route_id",
    "direction_id",
    "captured_at",
    "received_at",
    "lon",
    "lat",
    "x",
    "y",
]


def _reading(
    vehicle_id: str,
    minute: int = 0,
    *,
    route: str = "1012-10",
    direction: int = 1,
    position: tuple[float, float] = (-46.633309, -23.55052),
) -> dict[str, Any]:
    """A bronze document, as the collector writes it."""
    captured_at = START + dt.timedelta(minutes=minute)
    received_at = captured_at + dt.timedelta(milliseconds=15396)
    return store.reading_document(
        models.Reading(
            vehicle_id=vehicle_id,
            route=route,
            route_code=2705,
            direction=direction,
            accessible=True,
            captured_at=captured_at,
            location=models.Point(coordinates=position),
            lineage=models.Lineage(
                collection_run_id=RUN_ID,
                snapshot_id=f"{RUN_ID}:{received_at.isoformat()}",
                snapshot_hr="13:14",
                received_at=received_at,
            ),
        )
    )


def _fleet(vehicles: int = 40, minutes: int = 5) -> list[dict[str, Any]]:
    return [
        _reading(
            str(10000 + vehicle),
            minute,
            route=f"{1000 + vehicle % 4}-10",
            direction=1 + vehicle % 2,
            position=(-46.6 - vehicle / 1000, -23.5 - minute / 1000),
        )
        for vehicle in range(vehicles)
        for minute in range(minutes)
    ]


def _write_export(
    root: pathlib.Path,
    documents: list[dict[str, Any]],
    *,
    first_received: str = "2026-12-18T16:14:09.396Z",
    count: int | None = None,
) -> pathlib.Path:
    """Writes the files of an export the silver reads."""
    directory = root / RUN_ID
    directory.mkdir(parents=True)
    lines = [
        json_util.dumps(document, json_options=export.JSON_OPTIONS) + "\n"
        for document in documents
    ]
    readings = gzip.compress("".join(lines).encode(), mtime=0)
    raw = gzip.compress(b"", mtime=0)
    (directory / "readings.jsonl.gz").write_bytes(readings)
    (directory / "raw_snapshots.jsonl.gz").write_bytes(raw)
    files = {
        "readings.jsonl.gz": {
            "count": len(documents) if count is None else count,
            "sha256": hashlib.sha256(readings).hexdigest(),
        },
        "raw_snapshots.jsonl.gz": {
            "count": 1,
            "min": first_received,
            "sha256": hashlib.sha256(raw).hexdigest(),
        },
    }
    (directory / "manifest.json").write_text(
        json.dumps({"collection_run_id": RUN_ID, "files": files}),
        encoding="utf-8",
    )
    return directory


def _write_reference(
    root: pathlib.Path, dates: dict[str, str] | None = None
) -> pathlib.Path:
    """Writes a reference manifest, with the GTFS date of each file."""
    directory = root / "reference"
    dates = dates or {
        "shapes.parquet": DAY,
        "route_directions.parquet": DAY,
        "stops.parquet": DAY,
    }
    entries = [
        manifest.Entry(
            file=name,
            source="SPTrans GTFS",
            url="",
            date=date,
            license="",
            crs=None,
            feature_count=1,
        )
        for name, date in dates.items()
    ]
    city = manifest.Entry(
        file="districts.parquet",
        source="GeoSampa (Prefeitura de São Paulo)",
        url="",
        date="2026-01-02",
        license="",
        crs=None,
        feature_count=1,
    )
    manifest.update(directory / manifest.FILE_NAME, [*entries, city])
    return directory


def _read_all(directory: pathlib.Path) -> pd.DataFrame:
    frames = [stage.read_part(path) for path in stage.part_paths(directory)]
    return (
        pd.concat(frames)
        .sort_values(["vehicle_id", "captured_at"])
        .reset_index(drop=True)
    )


def test_parts_add_up_to_the_manifest_count(tmp_path):
    documents = _fleet()
    source = _write_export(tmp_path, documents)

    result = stage.stage_readings(source, tmp_path / "staged", parts=4)

    paths = stage.part_paths(tmp_path / "staged")
    assert len(paths) == 4
    rows = [pq.read_metadata(path).num_rows for path in paths]
    assert sum(rows) == result.readings == len(documents)
    staged = _read_all(tmp_path / "staged")
    assert set(staged["reading_id"]) == {d["_id"] for d in documents}


def test_each_vehicle_is_in_one_part(tmp_path):
    source = _write_export(tmp_path, _fleet())

    stage.stage_readings(source, tmp_path / "staged", parts=4, batch_rows=7)

    vehicles = [
        set(stage.read_part(path)["vehicle_id"])
        for path in stage.part_paths(tmp_path / "staged")
    ]
    assert all(vehicles)
    assert sum(len(part) for part in vehicles) == 40
    assert len(set.union(*vehicles)) == 40


def test_part_of_a_vehicle_is_stable():
    # Fixed values: the hash must not change between processes or versions.
    vehicles = ["76042", "3117", "10000", "10001"]
    assert [stage.part_of(v, 16) for v in vehicles] == [1, 9, 5, 3]


def test_columns_and_types_follow_the_contract(tmp_path):
    source = _write_export(tmp_path, [_reading("76042")])
    stage.stage_readings(source, tmp_path / "staged", parts=1)

    (path,) = stage.part_paths(tmp_path / "staged")
    frame = stage.read_part(path)

    assert list(frame.columns) == COLUMNS
    assert frame["direction_id"].dtype == "int64"
    assert str(frame["captured_at"].dtype) == "datetime64[ms, UTC]"
    assert str(frame["received_at"].dtype) == "datetime64[ms, UTC]"
    for column in ("lon", "lat", "x", "y"):
        assert frame[column].dtype == "float64"


def test_values_come_from_the_document(tmp_path):
    lon = -46.776529999999994
    document = _reading(
        "76042", route="7089-10", direction=2, position=(lon, -23.64456)
    )
    source = _write_export(tmp_path, [document])
    stage.stage_readings(source, tmp_path / "staged", parts=1)

    row = _read_all(tmp_path / "staged").iloc[0]

    assert row["reading_id"] == document["_id"]
    assert row["vehicle_id"] == "76042"
    assert row["route_id"] == "7089-10"
    assert row["captured_at"] == START
    assert row["received_at"] == START + dt.timedelta(milliseconds=15396)
    assert (row["lon"], row["lat"]) == (lon, -23.64456)


def test_api_direction_becomes_direction_id(tmp_path):
    documents = [_reading("1", direction=1), _reading("2", direction=2)]
    source = _write_export(tmp_path, documents)
    stage.stage_readings(source, tmp_path / "staged", parts=2)

    staged = _read_all(tmp_path / "staged").set_index("vehicle_id")

    assert staged["direction_id"].to_dict() == {"1": 0, "2": 1}


def test_positions_are_projected_to_epsg_31983(tmp_path):
    # Central meridian of UTM zone 23S: x is exactly 500 km, and at the
    # equator y is exactly the 10,000 km false northing.
    documents = [
        _reading("1", position=(-45.0, 0.0)),
        _reading("2", position=(-46.6, -23.5)),
    ]
    source = _write_export(tmp_path, documents)
    stage.stage_readings(source, tmp_path / "staged", parts=1)

    staged = _read_all(tmp_path / "staged")

    assert staged["x"].tolist() == pytest.approx(
        [500000, 336625.1319], abs=0.01
    )
    assert staged["y"].tolist() == pytest.approx(
        [10000000, 7400218.8603], abs=0.01
    )


def test_part_is_sorted_by_vehicle_and_time(tmp_path):
    source = _write_export(tmp_path, _fleet()[::-1])
    stage.stage_readings(source, tmp_path / "staged", parts=2, batch_rows=7)

    for path in stage.part_paths(tmp_path / "staged"):
        frame = stage.read_part(path)
        keys = frame[["vehicle_id", "captured_at"]]
        pd.testing.assert_frame_equal(
            keys, keys.sort_values(["vehicle_id", "captured_at"])
        )


def test_same_export_gives_the_same_bytes(tmp_path):
    source = _write_export(tmp_path, _fleet())
    for name in ("a", "b"):
        stage.stage_readings(source, tmp_path / name, parts=3, batch_rows=50)

    for a, b in zip(
        stage.part_paths(tmp_path / "a"),
        stage.part_paths(tmp_path / "b"),
        strict=True,
    ):
        assert a.name == b.name
        assert a.read_bytes() == b.read_bytes()


def test_number_of_parts_does_not_change_the_content(tmp_path):
    source = _write_export(tmp_path, _fleet())
    stage.stage_readings(source, tmp_path / "a", parts=1)
    stage.stage_readings(source, tmp_path / "b", parts=7, batch_rows=11)

    pd.testing.assert_frame_equal(
        _read_all(tmp_path / "a"), _read_all(tmp_path / "b")
    )


def test_read_routes_takes_whole_routes_from_every_part(tmp_path):
    source = _write_export(tmp_path, _fleet())
    stage.stage_readings(source, tmp_path / "staged", parts=4)

    frame = stage.read_routes(tmp_path / "staged", ["1001-10", "1003-10"])

    everything = _read_all(tmp_path / "staged")
    expected = everything[everything["route_id"].isin(["1001-10", "1003-10"])]
    assert len(expected) == 100
    pd.testing.assert_frame_equal(frame, expected.reset_index(drop=True))


def test_read_routes_without_routes_is_empty(tmp_path):
    source = _write_export(tmp_path, _fleet())
    stage.stage_readings(source, tmp_path / "staged", parts=2)

    frame = stage.read_routes(tmp_path / "staged", [])

    assert frame.empty
    assert list(frame.columns) == COLUMNS


def test_export_without_readings_gives_empty_parts(tmp_path):
    source = _write_export(tmp_path, [])

    result = stage.stage_readings(source, tmp_path / "staged", parts=2)

    assert result.readings == 0
    assert len(stage.part_paths(tmp_path / "staged")) == 2
    assert list(_read_all(tmp_path / "staged").columns) == COLUMNS


def test_count_different_from_the_manifest_fails(tmp_path):
    source = _write_export(tmp_path, _fleet(2, 2), count=5)

    with pytest.raises(stage.StageError, match=r"4 readings.*manifest.*5"):
        stage.stage_readings(source, tmp_path / "staged")

    assert not (tmp_path / "staged").exists()


@pytest.mark.parametrize("direction", [0, 3])
def test_unknown_direction_fails(tmp_path, direction):
    document = _reading("76042") | {"direction": direction}
    source = _write_export(tmp_path, [_reading("1"), document])

    with pytest.raises(stage.StageError, match=f"direction {direction}"):
        stage.stage_readings(source, tmp_path / "staged")


def test_missing_field_fails(tmp_path):
    document = _reading("76042")
    del document["route"]
    source = _write_export(tmp_path, [_reading("1"), document])

    with pytest.raises(stage.StageError, match="route_id"):
        stage.stage_readings(source, tmp_path / "staged")


def test_existing_output_is_not_mixed_with_the_new_one(tmp_path):
    source = _write_export(tmp_path, _fleet(2, 2))
    stage.stage_readings(source, tmp_path / "staged", parts=3)

    with pytest.raises(FileExistsError):
        stage.stage_readings(source, tmp_path / "staged", parts=2)


def test_check_export_accepts_an_intact_export(tmp_path):
    stage.check_export(_write_export(tmp_path, _fleet(2, 2)))


def test_check_export_names_the_changed_file(tmp_path):
    source = _write_export(tmp_path, _fleet(2, 2))
    with (source / "readings.jsonl.gz").open("ab") as file:
        file.write(b"\0")

    with pytest.raises(stage.StageError, match=r"readings\.jsonl\.gz.*sha256"):
        stage.check_export(source)


def test_check_export_names_the_missing_file(tmp_path):
    source = _write_export(tmp_path, _fleet(2, 2))
    (source / "raw_snapshots.jsonl.gz").unlink()

    with pytest.raises(
        stage.StageError, match=r"raw_snapshots\.jsonl\.gz.*missing"
    ):
        stage.check_export(source)


def test_check_export_without_manifest(tmp_path):
    with pytest.raises(stage.StageError, match=r"no manifest\.json"):
        stage.check_export(tmp_path)


def test_check_reference_accepts_the_gtfs_of_the_day(tmp_path):
    source = _write_export(tmp_path, [])
    stage.check_reference(source, _write_reference(tmp_path))


def test_check_reference_uses_the_local_day(tmp_path):
    # 02:30 UTC of the 19th is still 23:30 of the 18th in São Paulo.
    source = _write_export(
        tmp_path, [], first_received="2026-12-19T02:30:00.000Z"
    )
    stage.check_reference(source, _write_reference(tmp_path))


def test_check_reference_rejects_the_gtfs_of_another_day(tmp_path):
    source = _write_export(tmp_path, [])
    reference = _write_reference(
        tmp_path, {"shapes.parquet": DAY, "stops.parquet": "2026-12-17"}
    )

    with pytest.raises(stage.StageError) as caught:
        stage.check_reference(source, reference)

    message = str(caught.value)
    assert "stops.parquet (2026-12-17)" in message
    assert "shapes.parquet" not in message
    assert "peabiru reference gtfs data/raw/gtfs/2026-12-18.zip" in message


def test_check_reference_without_gtfs_layers(tmp_path):
    source = _write_export(tmp_path, [])

    with pytest.raises(stage.StageError, match="peabiru reference gtfs"):
        stage.check_reference(source, tmp_path / "nothing")


def test_settings_match_the_spec():
    text = SPEC.read_text(encoding="utf-8")
    table = text.split("## Configuração")[1].split("## Comandos")[0]
    names = set(re.findall(r"`([A-Z_]+)`", table))

    assert {name: getattr(settings, name) for name in names} == {
        "OFF_ROUTE_M": 50,
        "JUMP_MIN_DISTANCE_M": 2000,
        "JUMP_MIN_SPEED_KMH": 120,
        "JUMP_RETURN_M": 500,
        "TRIP_MAX_GAP_S": 300,
        "TRIP_MAX_BACKWARD_M": 500,
        "SPLIT_MIN_READINGS": 20,
        "SPLIT_MIN_FIT": 0.95,
        "SPLIT_MOVED_M": 30,
        "OUTSIDE_CITY_M": 2000,
        "CORRIDOR_MAX_DISTANCE_M": 30,
        "CORRIDOR_MAX_GAP_M": 50,
        "CORRIDOR_MIN_OVERLAP_M": 300,
        "DIRECTION_FIX_MIN_ADVANCE_M": 1500,
        "DIRECTION_FIX_MIN_READINGS": 4,
        "DIRECTION_FIX_MAX_SPEED_KMH": 60,
        "DIRECTION_FIX_SWITCH_M": 500,
    }
    assert settings.QUARANTINE_MAX_RATE == {
        "route_not_in_gtfs": 0.005,
        "outside_city": 0.001,
        "off_route": 0.001,
        "impossible_jump": 0.005,
    }


def test_settings_have_the_limits_the_spec_does_not_list():
    assert settings.SPLIT_FIT_DISTANCE_M == 20
    assert settings.SPLIT_MIN_SHARE == 0.05
    assert settings.SPLIT_MAX_SHARE == 0.95
    assert settings.TRIP_END_TOLERANCE_M == 500
    assert settings.TRIP_END_TOLERANCE_SHARE == 0.1
