"""Tests for ``export``: raw, bronze and GTFS of a run, ready to reimport."""

from collections.abc import Iterator
import datetime as dt
import gzip
import hashlib
import json
import pathlib
from typing import Any
import uuid

from bson import json_util
import pymongo
import pymongo.database
import pytest
import typer.testing

from collector import scripted_run
from peabiru import cli
from peabiru.collector import export
from peabiru.collector import predictions
from peabiru.collector import store

RUN_ID = scripted_run.RUN_ID
EXPORTED_AT = dt.datetime(2026, 12, 18, 3, 0, tzinfo=dt.UTC)
GTFS_BYTES = b"PK\x05\x06" + b"\x00" * 18  # An empty zip is enough here.
COLLECTIONS = (
    store.RAW_SNAPSHOTS,
    store.READINGS,
    predictions.RAW_PREDICTIONS,
    predictions.PREDICTIONS,
)
FILES = {f"{name}.jsonl.gz" for name in COLLECTIONS}


@pytest.fixture
def other_db(
    mongo_client: pymongo.MongoClient,
) -> Iterator[pymongo.database.Database]:
    """A second empty database, where the export is reimported."""
    name = f"peabiru_test_{uuid.uuid4().hex[:12]}"
    yield mongo_client[name]
    mongo_client.drop_database(name)


@pytest.fixture
def gtfs_dir(tmp_path: pathlib.Path) -> pathlib.Path:
    """``data/raw/gtfs`` with the GTFS of the run day."""
    directory = tmp_path / "gtfs"
    directory.mkdir()
    (directory / f"{RUN_ID}.zip").write_bytes(GTFS_BYTES)
    return directory


def _export(
    db: pymongo.database.Database,
    destination: pathlib.Path,
    gtfs_dir: pathlib.Path,
    run_id: str = RUN_ID,
) -> export.ExportResult:
    return export.export_run(
        db,
        run_id,
        destination,
        gtfs_dir=gtfs_dir,
        now=lambda: EXPORTED_AT,
    )


def _all(db: pymongo.database.Database, name: str) -> list[dict[str, Any]]:
    return list(db[name].find().sort("_id", 1))


def _sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.integration
def test_reimport_gives_the_same_documents(
    mongo_db, other_db, gtfs_dir, tmp_path
):
    scripted_run.collect(mongo_db)
    result = _export(mongo_db, tmp_path / "out", gtfs_dir)

    counts = export.import_run(other_db, result.directory)

    for name in COLLECTIONS:
        assert len(_all(other_db, name)) == len(_all(mongo_db, name)) > 0
        assert _all(other_db, name) == _all(mongo_db, name)
        assert counts[name] == len(_all(mongo_db, name))


@pytest.mark.integration
def test_reimport_keeps_bson_types(mongo_db, other_db, gtfs_dir, tmp_path):
    # Relaxed JSON would bring an int64 back as an int32, and Python
    # equality would not notice.
    scripted_run.collect(mongo_db)
    result = _export(mongo_db, tmp_path / "out", gtfs_dir)
    export.import_run(other_db, result.directory)

    # Canonical Extended JSON spells out each BSON type (int32, int64,
    # double, date), nested fields included.
    for name in COLLECTIONS:
        assert _canonical(other_db, name) == _canonical(mongo_db, name)


def _canonical(db: pymongo.database.Database, name: str) -> list[str]:
    return [
        json_util.dumps(d, json_options=json_util.CANONICAL_JSON_OPTIONS)
        for d in _all(db, name)
    ]


@pytest.mark.integration
def test_export_writes_files_and_manifest(mongo_db, gtfs_dir, tmp_path):
    scripted_run.collect(mongo_db)

    result = _export(mongo_db, tmp_path / "out", gtfs_dir)

    directory = tmp_path / "out" / RUN_ID
    assert result.directory == directory
    assert sorted(
        str(p.relative_to(directory)) for p in directory.rglob("*.*")
    ) == [
        f"gtfs/{RUN_ID}.zip",
        "manifest.json",
        "predictions.jsonl.gz",
        "raw_predictions.jsonl.gz",
        "raw_snapshots.jsonl.gz",
        "readings.jsonl.gz",
    ]
    assert (directory / "gtfs" / f"{RUN_ID}.zip").read_bytes() == GTFS_BYTES

    manifest = json.loads((directory / "manifest.json").read_text())
    assert manifest["collection_run_id"] == RUN_ID
    assert manifest["exported_at"] == "2026-12-18T03:00:00.000Z"
    assert manifest["gtfs_missing"] is None
    files = manifest["files"]
    assert set(files) == FILES | {f"gtfs/{RUN_ID}.zip"}
    for path, entry in files.items():
        assert entry["sha256"] == _sha256(directory / path)

    raw = _all(mongo_db, store.RAW_SNAPSHOTS)
    received = sorted(d["received_at"] for d in raw)
    assert files["raw_snapshots.jsonl.gz"]["collection"] == "raw_snapshots"
    assert files["raw_snapshots.jsonl.gz"]["count"] == len(raw)
    assert files["raw_snapshots.jsonl.gz"]["time_field"] == "received_at"
    assert files["raw_snapshots.jsonl.gz"]["min"] == _iso(received[0])
    assert files["raw_snapshots.jsonl.gz"]["max"] == _iso(received[-1])

    readings = _all(mongo_db, store.READINGS)
    captured = sorted(d["captured_at"] for d in readings)
    assert files["readings.jsonl.gz"]["count"] == len(readings)
    assert files["readings.jsonl.gz"]["time_field"] == "captured_at"
    assert files["readings.jsonl.gz"]["min"] == _iso(captured[0])
    assert files["readings.jsonl.gz"]["max"] == _iso(captured[-1])

    raw_answers = _all(mongo_db, predictions.RAW_PREDICTIONS)
    answered = sorted(d["received_at"] for d in raw_answers)
    entry = files["raw_predictions.jsonl.gz"]
    assert entry["collection"] == "raw_predictions"
    assert entry["count"] == len(raw_answers) > 0
    assert entry["time_field"] == "received_at"
    assert entry["min"] == _iso(answered[0])
    assert entry["max"] == _iso(answered[-1])

    bronze_predictions = _all(mongo_db, predictions.PREDICTIONS)
    queried = sorted(d["queried_at"] for d in bronze_predictions)
    entry = files["predictions.jsonl.gz"]
    assert entry["collection"] == "predictions"
    assert entry["count"] == len(bronze_predictions) > 0
    assert entry["time_field"] == "queried_at"
    assert entry["min"] == _iso(queried[0])
    assert entry["max"] == _iso(queried[-1])

    assert result.counts == {
        "raw_snapshots": len(raw),
        "readings": len(readings),
        "raw_predictions": len(raw_answers),
        "predictions": len(bronze_predictions),
    }
    assert result.gtfs_missing is None


def _iso(moment: dt.datetime) -> str:
    return (
        moment.astimezone(dt.UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


@pytest.mark.integration
def test_a_run_without_predictions_exports_empty_files(
    mongo_db, other_db, gtfs_dir, tmp_path
):
    # PREDICTION_ROUTES empty turns predictions off; the export keeps the
    # same files, empty, so every export has the same shape.
    scripted_run.collect(mongo_db, prediction_routes=())
    assert _all(mongo_db, predictions.RAW_PREDICTIONS) == []

    result = _export(mongo_db, tmp_path / "out", gtfs_dir)

    manifest = json.loads((result.directory / "manifest.json").read_text())
    assert set(manifest["files"]) == FILES | {f"gtfs/{RUN_ID}.zip"}
    for name in (predictions.RAW_PREDICTIONS, predictions.PREDICTIONS):
        entry = manifest["files"][f"{name}.jsonl.gz"]
        assert entry["count"] == 0
        assert entry["min"] is None
        assert entry["max"] is None
        assert result.counts[name] == 0
        with gzip.open(result.directory / f"{name}.jsonl.gz") as file:
            assert file.read() == b""

    counts = export.import_run(other_db, result.directory)

    assert counts[predictions.RAW_PREDICTIONS] == 0
    assert counts[predictions.PREDICTIONS] == 0
    assert counts[store.READINGS] == len(_all(mongo_db, store.READINGS)) > 0


@pytest.mark.integration
def test_import_creates_the_collector_indexes(
    mongo_db, other_db, gtfs_dir, tmp_path
):
    scripted_run.collect(mongo_db)
    result = _export(mongo_db, tmp_path / "out", gtfs_dir)

    export.import_run(other_db, result.directory)

    for name in COLLECTIONS:
        assert _indexes(other_db, name) == _indexes(mongo_db, name)
    assert any(
        index.get("unique")
        for index in other_db[predictions.PREDICTIONS]
        .index_information()
        .values()
    )


def _indexes(db: pymongo.database.Database, name: str) -> dict[str, Any]:
    """Index name to key, uniqueness and partial filter."""
    return {
        index_name: (
            index["key"],
            index.get("unique", False),
            index.get("partialFilterExpression"),
        )
        for index_name, index in db[name].index_information().items()
    }


@pytest.mark.integration
def test_export_lines_are_sorted_by_id(mongo_db, gtfs_dir, tmp_path):
    scripted_run.collect(mongo_db)
    result = _export(mongo_db, tmp_path / "out", gtfs_dir)

    with gzip.open(result.directory / "readings.jsonl.gz", "rt") as lines:
        ids = [json.loads(line)["_id"] for line in lines]

    assert ids == sorted(ids)
    assert len(ids) == len(_all(mongo_db, store.READINGS))


@pytest.mark.integration
def test_export_is_deterministic(mongo_db, gtfs_dir, tmp_path):
    scripted_run.collect(mongo_db)

    first = _export(mongo_db, tmp_path / "a", gtfs_dir)
    second = _export(mongo_db, tmp_path / "b", gtfs_dir)

    assert (first.directory / "manifest.json").read_bytes() == (
        second.directory / "manifest.json"
    ).read_bytes()


@pytest.mark.integration
def test_export_takes_only_its_own_run(mongo_db, other_db, gtfs_dir, tmp_path):
    scripted_run.collect(mongo_db, run_id="run-a")
    later = scripted_run.START + dt.timedelta(days=1)
    scripted_run.collect(mongo_db, run_id="run-b", start=later)

    result = _export(mongo_db, tmp_path / "out", gtfs_dir, run_id="run-a")
    export.import_run(other_db, result.directory)

    raw = _all(other_db, store.RAW_SNAPSHOTS)
    readings = _all(other_db, store.READINGS)
    assert {d["collection_run_id"] for d in raw} == {"run-a"}
    assert {d["lineage"]["collection_run_id"] for d in readings} == {"run-a"}
    assert readings == list(
        mongo_db[store.READINGS]
        .find({"lineage.collection_run_id": "run-a"})
        .sort("_id", 1)
    )
    raw_answers = _all(other_db, predictions.RAW_PREDICTIONS)
    bronze_predictions = _all(other_db, predictions.PREDICTIONS)
    assert {d["collection_run_id"] for d in raw_answers} == {"run-a"}
    assert bronze_predictions == list(
        mongo_db[predictions.PREDICTIONS]
        .find({"lineage.collection_run_id": "run-a"})
        .sort("_id", 1)
    )
    assert bronze_predictions


@pytest.mark.integration
def test_export_picks_the_gtfs_of_the_first_snapshot_day(
    mongo_db, gtfs_dir, tmp_path
):
    # The run id is not a date; the GTFS is the one of the day it started.
    scripted_run.collect(mongo_db, run_id="sample-2h")

    result = _export(mongo_db, tmp_path / "out", gtfs_dir, run_id="sample-2h")

    assert (result.directory / "gtfs" / f"{RUN_ID}.zip").exists()


@pytest.mark.integration
def test_export_goes_on_without_the_gtfs(mongo_db, tmp_path):
    scripted_run.collect(mongo_db)
    empty = tmp_path / "no-gtfs"
    empty.mkdir()

    result = _export(mongo_db, tmp_path / "out", empty)

    manifest = json.loads((result.directory / "manifest.json").read_text())
    expected = str(empty / f"{RUN_ID}.zip")
    assert result.gtfs_missing == expected
    assert manifest["gtfs_missing"] == expected
    assert set(manifest["files"]) == FILES
    assert not (result.directory / "gtfs").exists()


@pytest.mark.integration
def test_export_refuses_a_run_without_raw(mongo_db, gtfs_dir, tmp_path):
    scripted_run.collect(mongo_db)

    with pytest.raises(export.NoRawSnapshotsError, match="typo-run"):
        _export(mongo_db, tmp_path / "out", gtfs_dir, run_id="typo-run")

    assert not (tmp_path / "out").exists()


@pytest.mark.integration
def test_export_refuses_an_existing_export(mongo_db, gtfs_dir, tmp_path):
    scripted_run.collect(mongo_db)
    _export(mongo_db, tmp_path / "out", gtfs_dir)
    before = _sha256(tmp_path / "out" / RUN_ID / "manifest.json")

    with pytest.raises(FileExistsError):
        _export(mongo_db, tmp_path / "out", gtfs_dir)

    assert _sha256(tmp_path / "out" / RUN_ID / "manifest.json") == before


@pytest.mark.integration
def test_export_replaces_a_partial_export(mongo_db, gtfs_dir, tmp_path):
    scripted_run.collect(mongo_db)
    partial = tmp_path / "out" / f"{RUN_ID}.partial"
    partial.mkdir(parents=True)
    (partial / "leftover").write_text("from a failed export")

    result = _export(mongo_db, tmp_path / "out", gtfs_dir)

    assert not partial.exists()
    assert not (result.directory / "leftover").exists()


@pytest.mark.integration
def test_import_refuses_a_corrupted_file(
    mongo_db, other_db, gtfs_dir, tmp_path
):
    scripted_run.collect(mongo_db)
    result = _export(mongo_db, tmp_path / "out", gtfs_dir)
    readings = result.directory / "readings.jsonl.gz"
    readings.write_bytes(readings.read_bytes()[:-8])

    with pytest.raises(export.ChecksumError, match="readings"):
        export.import_run(other_db, result.directory)

    assert other_db.list_collection_names() == []


def test_export_refuses_gcs(tmp_path):
    with pytest.raises(export.UnsupportedDestinationError, match="gs://"):
        export.export_run(
            None,  # type: ignore[arg-type]  # Fails before touching Mongo.
            RUN_ID,
            "gs://bucket/exports",
            gtfs_dir=tmp_path,
        )


# The command line.


def test_cli_prints_the_export(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SPTRANS_TOKEN", scripted_run.FAKE_TOKEN)
    seen: dict[str, Any] = {}

    def fake_export(settings, collection_run_id, destination, *, gtfs_dir):
        seen.update(
            run_id=collection_run_id, destination=destination, gtfs=gtfs_dir
        )
        return export.ExportResult(
            directory=pathlib.Path(destination) / collection_run_id,
            counts={"raw_snapshots": 5, "readings": 7},
            gtfs_missing=None,
        )

    monkeypatch.setattr(export, "export", fake_export)

    result = typer.testing.CliRunner().invoke(
        cli.app, ["export", "test-run", "data/export"]
    )

    assert result.exit_code == 0, result.output
    assert seen == {
        "run_id": "test-run",
        "destination": "data/export",
        "gtfs": export.GTFS_DIR,
    }
    assert "5 raw_snapshots" in result.output
    assert "7 readings" in result.output
    assert "data/export/test-run" in result.output
    assert "warning" not in result.output.lower()


def test_cli_warns_when_the_gtfs_is_missing(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SPTRANS_TOKEN", scripted_run.FAKE_TOKEN)

    def fake_export(settings, collection_run_id, destination, *, gtfs_dir):
        return export.ExportResult(
            directory=pathlib.Path(destination) / collection_run_id,
            counts={"raw_snapshots": 5, "readings": 7},
            gtfs_missing="data/raw/gtfs/2026-12-17.zip",
        )

    monkeypatch.setattr(export, "export", fake_export)

    result = typer.testing.CliRunner().invoke(
        cli.app, ["export", "test-run", "out"]
    )

    assert result.exit_code == 0, result.output
    assert "warning" in result.output.lower()
    assert "data/raw/gtfs/2026-12-17.zip" in result.output


def test_cli_refuses_gcs(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SPTRANS_TOKEN", scripted_run.FAKE_TOKEN)

    result = typer.testing.CliRunner().invoke(
        cli.app, ["export", "test-run", "gs://bucket/exports"]
    )

    assert result.exit_code == 1
    assert "gs://" in result.output
    assert "not supported yet" in result.output


def test_cli_fails_on_a_run_without_raw(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SPTRANS_TOKEN", scripted_run.FAKE_TOKEN)

    def fake_export(settings, collection_run_id, destination, *, gtfs_dir):
        raise export.NoRawSnapshotsError(collection_run_id)

    monkeypatch.setattr(export, "export", fake_export)

    result = typer.testing.CliRunner().invoke(
        cli.app, ["export", "typo-run", "out"]
    )

    assert result.exit_code == 1
    assert "typo-run" in result.output
