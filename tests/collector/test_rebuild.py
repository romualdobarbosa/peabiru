"""Tests for ``rebuild-bronze``: bronze rebuilt from raw, same as collected."""

import datetime as dt
from typing import Any

import pymongo.database
import pytest
import typer.testing

from collector import scripted_run
from peabiru import cli
from peabiru.collector import predictions
from peabiru.collector import rebuild
from peabiru.collector import store

FAKE_TOKEN = scripted_run.FAKE_TOKEN
RUN_ID = scripted_run.RUN_ID
START = scripted_run.START


def _bronze(db: pymongo.database.Database) -> list[dict[str, Any]]:
    """Every reading, sorted by ``_id``, ``_id`` and lineage included."""
    return list(db[store.READINGS].find().sort("_id", 1))


def _raw(db: pymongo.database.Database) -> list[dict[str, Any]]:
    return list(db[store.RAW_SNAPSHOTS].find().sort("_id", 1))


def _predictions(db: pymongo.database.Database) -> list[dict[str, Any]]:
    """Every bronze prediction, sorted by ``_id``, lineage included."""
    return list(db[predictions.PREDICTIONS].find().sort("_id", 1))


def _raw_predictions(db: pymongo.database.Database) -> list[dict[str, Any]]:
    return list(db[predictions.RAW_PREDICTIONS].find().sort("_id", 1))


@pytest.mark.integration
def test_rebuild_twice_gives_the_bronze_written_during_collection(mongo_db):
    scripted_run.collect(mongo_db)
    collected = _bronze(mongo_db)
    raw_before = _raw(mongo_db)
    # The scripted run really has every case: bad hr, failure, conflict.
    assert [d["hr"] for d in raw_before if d["hr_at"] is None] == ["14h34"]
    assert len(collected) > 0

    first = rebuild.rebuild_bronze(mongo_db, RUN_ID)
    after_first = _bronze(mongo_db)
    second = rebuild.rebuild_bronze(mongo_db, RUN_ID)
    after_second = _bronze(mongo_db)

    assert after_first == collected
    assert after_second == collected
    assert first == second
    assert _raw(mongo_db) == raw_before


@pytest.mark.integration
def test_rebuild_with_several_snapshots_per_minute(mongo_db):
    scripted_run.collect(mongo_db, refresh_s=15)
    collected = _bronze(mongo_db)
    raw = _raw(mongo_db)
    hrs = [d["hr"] for d in raw]
    assert hrs.count("14:32") == 2
    assert hrs.count("14:33") == 4

    result = rebuild.rebuild_bronze(mongo_db, RUN_ID)

    assert _bronze(mongo_db) == collected
    assert result.raw_snapshots == len(raw)
    assert {r["lineage"]["snapshot_id"] for r in collected} <= {
        d["_id"] for d in raw
    }


@pytest.mark.integration
def test_rebuild_across_midnight(mongo_db):
    # 23:59:20 in São Paulo: polls at :20, :35, :50, then 00:00:05 and :20.
    scripted_run.collect(
        mongo_db,
        start=dt.datetime(2026, 12, 18, 2, 59, 20, tzinfo=dt.UTC),
        duration=dt.timedelta(minutes=1, seconds=15),
        refresh_s=15,
    )
    collected = _bronze(mongo_db)
    collected_predictions = _predictions(mongo_db)
    raw = _raw(mongo_db)
    # Ids sort by reception, so the 23:59 snapshots come first.
    assert [d["hr"] for d in raw] == ["23:59"] * 3 + ["00:00"] * 2

    rebuild.rebuild_bronze(mongo_db, RUN_ID)

    assert _bronze(mongo_db) == collected
    assert _predictions(mongo_db) == collected_predictions


@pytest.mark.integration
def test_rebuild_points_to_raw_ids_of_the_old_format(mongo_db):
    scripted_run.collect(mongo_db)
    raw = mongo_db[store.RAW_SNAPSHOTS]
    document = raw.find_one({"hr": "14:32"})
    assert document is not None
    raw.delete_one({"_id": document["_id"]})
    old_id = f"{RUN_ID}:2026-12-17T14:32"
    del document["content_hash"]
    raw.insert_one(document | {"_id": old_id})

    rebuild.rebuild_bronze(mongo_db, RUN_ID)

    ids = mongo_db[store.READINGS].distinct(
        "lineage.snapshot_id", {"lineage.snapshot_hr": "14:32"}
    )
    assert ids == [old_id]


@pytest.mark.integration
def test_rebuild_twice_gives_the_predictions_written_during_collection(
    mongo_db,
):
    scripted_run.collect(mongo_db)
    collected = _predictions(mongo_db)
    raw_before = _raw_predictions(mongo_db)
    assert len(raw_before) == 4
    assert len(collected) > 0

    first = rebuild.rebuild_bronze(mongo_db, RUN_ID)
    after_first = _predictions(mongo_db)
    second = rebuild.rebuild_bronze(mongo_db, RUN_ID)

    assert after_first == collected
    assert _predictions(mongo_db) == collected
    assert first == second
    assert _raw_predictions(mongo_db) == raw_before


@pytest.mark.integration
def test_rebuild_rebuilds_lost_predictions(mongo_db):
    scripted_run.collect(mongo_db)
    collected = _predictions(mongo_db)
    mongo_db[predictions.PREDICTIONS].drop()

    result = rebuild.rebuild_bronze(mongo_db, RUN_ID)

    assert _predictions(mongo_db) == collected
    assert result.predictions_deleted == 0
    assert result.predictions_inserted == len(collected)


@pytest.mark.integration
def test_rebuild_reports_what_it_did(mongo_db):
    scripted_run.collect(mongo_db)
    collected = len(_bronze(mongo_db))

    result = rebuild.rebuild_bronze(mongo_db, RUN_ID)

    # Two minutes from 14:32:40: hr 14:32, 14:33 and the bad 14h34.
    assert result.raw_snapshots == 3
    assert result.readings_deleted == collected
    assert result.readings_inserted == collected
    # The bad vehicle of 14:32 and the bad hr itself.
    assert result.schema_failures == 2
    assert result.conflicts == 1
    assert result.readings_unchanged == 0
    # Two prediction rounds of two directions; one direction has no stops and
    # the other has 57 predictions.
    assert result.raw_predictions == 4
    assert result.predictions_deleted == 114
    assert result.predictions_inserted == 114
    assert result.predictions_unchanged == 0
    assert result.prediction_schema_failures == 0
    assert result.prediction_conflicts == 0


@pytest.mark.integration
def test_rebuild_keeps_the_first_value_of_a_conflict(mongo_db):
    scripted_run.collect(mongo_db)
    # The first vehicle of 14:32, repeated elsewhere by 14:33.
    vehicle = mongo_db[store.READINGS].find_one(
        {"lineage.snapshot_hr": "14:32", "vehicle_id": "73835"}
    )
    assert vehicle is not None

    rebuild.rebuild_bronze(mongo_db, RUN_ID)

    stored = mongo_db[store.READINGS].find_one({"_id": vehicle["_id"]})
    assert stored == vehicle
    assert stored["lineage"]["snapshot_hr"] == "14:32"


@pytest.mark.integration
def test_rebuild_rebuilds_a_lost_bronze(mongo_db):
    scripted_run.collect(mongo_db)
    collected = _bronze(mongo_db)
    mongo_db[store.READINGS].drop()

    rebuild.rebuild_bronze(mongo_db, RUN_ID)

    assert _bronze(mongo_db) == collected


@pytest.mark.integration
def test_rebuild_touches_only_its_own_run(mongo_db):
    scripted_run.collect(mongo_db, run_id="run-a")
    # A later run, a day later: no key in common with run-a.
    scripted_run.collect(
        mongo_db, run_id="run-b", start=START + dt.timedelta(days=1)
    )
    run_b = list(
        mongo_db[store.READINGS]
        .find({"lineage.collection_run_id": "run-b"})
        .sort("_id", 1)
    )
    collected = _bronze(mongo_db)
    collected_predictions = _predictions(mongo_db)
    mongo_db[store.READINGS].delete_many({"lineage.collection_run_id": "run-a"})
    mongo_db[predictions.PREDICTIONS].delete_many(
        {"lineage.collection_run_id": "run-a"}
    )

    result = rebuild.rebuild_bronze(mongo_db, "run-a")

    assert _bronze(mongo_db) == collected
    assert _predictions(mongo_db) == collected_predictions
    assert result.readings_deleted == 0
    assert result.predictions_deleted == 0
    assert (
        list(
            mongo_db[store.READINGS]
            .find({"lineage.collection_run_id": "run-b"})
            .sort("_id", 1)
        )
        == run_b
    )


@pytest.mark.integration
def test_a_reading_shared_by_two_runs_stays_with_the_first(mongo_db):
    # Same clock, two run ids: every reading of run-b repeats one of run-a.
    scripted_run.collect(mongo_db, run_id="run-a")
    scripted_run.collect(mongo_db, run_id="run-b")
    collected = _bronze(mongo_db)
    assert {r["lineage"]["collection_run_id"] for r in collected} == {"run-a"}

    rebuilt_b = rebuild.rebuild_bronze(mongo_db, "run-b")
    rebuilt_a = rebuild.rebuild_bronze(mongo_db, "run-a")

    assert rebuilt_b.readings_deleted == 0
    assert rebuilt_b.readings_inserted == 0
    assert rebuilt_b.readings_unchanged == len(collected)
    assert rebuilt_a.readings_deleted == len(collected)
    assert _bronze(mongo_db) == collected


@pytest.mark.integration
def test_rebuild_refuses_a_run_without_raw(mongo_db):
    scripted_run.collect(mongo_db)
    collected = _bronze(mongo_db)

    with pytest.raises(rebuild.NoRawSnapshotsError, match="typo-run"):
        rebuild.rebuild_bronze(mongo_db, "typo-run")

    assert _bronze(mongo_db) == collected


# The command line.


def test_cli_prints_the_counts(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SPTRANS_TOKEN", FAKE_TOKEN)
    seen: dict[str, Any] = {}

    def fake_rebuild(settings, collection_run_id):
        seen.update(settings=settings, run_id=collection_run_id)
        return rebuild.RebuildResult(
            raw_snapshots=5,
            readings_deleted=7,
            readings_inserted=8,
            readings_unchanged=1,
            schema_failures=2,
            conflicts=3,
            raw_predictions=4,
            predictions_deleted=9,
            predictions_inserted=10,
            predictions_unchanged=6,
            prediction_schema_failures=11,
            prediction_conflicts=12,
        )

    monkeypatch.setattr(rebuild, "rebuild", fake_rebuild)

    result = typer.testing.CliRunner().invoke(
        cli.app, ["rebuild-bronze", "test-run"]
    )

    assert result.exit_code == 0, result.output
    assert seen["run_id"] == "test-run"
    for expected in (
        "5 raw snapshots read",
        "7 readings deleted",
        "8 readings written",
        "1 readings unchanged",
        "2 schema failures",
        "3 conflicts",
        "4 raw predictions read",
        "9 predictions deleted",
        "10 predictions written",
        "6 predictions unchanged",
        "11 prediction schema failures",
        "12 prediction conflicts",
    ):
        assert expected in result.output
    assert FAKE_TOKEN not in result.output


def test_cli_fails_on_a_run_without_raw(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SPTRANS_TOKEN", FAKE_TOKEN)

    def fake_rebuild(settings, collection_run_id):
        raise rebuild.NoRawSnapshotsError(collection_run_id)

    monkeypatch.setattr(rebuild, "rebuild", fake_rebuild)

    result = typer.testing.CliRunner().invoke(
        cli.app, ["rebuild-bronze", "typo-run"]
    )

    assert result.exit_code == 1
    assert "typo-run" in result.output
