"""Tests for ``rebuild-bronze``: bronze rebuilt from raw, same as collected."""

import datetime as dt
from typing import Any

import httpx
import pydantic
import pymongo.database
import pytest
import typer.testing

from collector import fake_api
from peabiru import cli
from peabiru.collector import api
from peabiru.collector import loop
from peabiru.collector import predictions
from peabiru.collector import rebuild
from peabiru.collector import store

FAKE_TOKEN = "fake-token-0123456789abcdef"
RUN_ID = "2026-12-17"
INTERVAL_S = 15
# 14:32:40 in São Paulo, as in test_loop: two polls per hr.
START = dt.datetime(2026, 12, 17, 17, 32, 40, tzinfo=dt.UTC)
REQUEST_S = 0.25


class ScriptedPositions:
    """``AdvancingPositions`` with per-``hr`` edits, to put every case in raw.

    - 14:32: one vehicle with a bad latitude (a schema failure).
    - 14:33: one extra vehicle that repeats a 14:32 reading (same vehicle and
      ``ta``) somewhere else: a conflict, the first value must win.
    - 14:34: ``hr`` is not ``HH:MM``, so raw keeps it under its reception
      time and bronze gets nothing from it.
    """

    def __init__(self, clock: fake_api.FakeClock) -> None:
        self.advancing = fake_api.AdvancingPositions(clock)
        self.first_reading: dict[str, Any] | None = None

    def __call__(self) -> fake_api.Body:
        body = self.advancing()
        hr = body["hr"]
        if hr == "14:32":
            body["l"][1]["vs"][0]["py"] = "north"
            self.first_reading = dict(body["l"][0]["vs"][0])
        elif hr == "14:33":
            assert self.first_reading is not None
            moved = {**self.first_reading, "px": -46.6}
            body["l"][0]["vs"].append(moved)
        elif hr == "14:34":
            body["hr"] = "14h34"
        return body


def _collect(
    db: pymongo.database.Database,
    *,
    run_id: str = RUN_ID,
    duration: dt.timedelta = dt.timedelta(minutes=2),
    start: dt.datetime = START,
) -> None:
    """Runs a simulated collection into ``db``, as ``peabiru collect`` does.

    Predictions of ``8000-10`` (one direction in the fixture) are collected
    too: a round at the start and one a minute later.
    """
    clock = fake_api.FakeClock(start)
    olho_vivo = fake_api.FakeApi(
        ScriptedPositions(clock), fake_api.AdvancingPredictions(clock)
    )
    olho_vivo.on_request = lambda request: clock.advance(REQUEST_S)
    with api.OlhoVivoClient(
        pydantic.SecretStr(FAKE_TOKEN),
        transport=httpx.MockTransport(olho_vivo),
        sleep=clock.sleep,
    ) as client:
        poller = predictions.Poller(
            client,
            predictions.MongoSink(db),
            routes=[fake_api.PREDICTIONS_ROUTE],
            collection_run_id=run_id,
            now=clock.now,
            monotonic=clock.monotonic,
        )
        loop.Collector(
            client,
            loop.MongoSink(db),
            collection_run_id=run_id,
            interval_s=INTERVAL_S,
            now=clock.now,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
            prediction_poller=poller,
        ).run(duration)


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
    _collect(mongo_db)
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
def test_rebuild_twice_gives_the_predictions_written_during_collection(
    mongo_db,
):
    _collect(mongo_db)
    collected = _predictions(mongo_db)
    raw_before = _raw_predictions(mongo_db)
    assert len(raw_before) == 2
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
    _collect(mongo_db)
    collected = _predictions(mongo_db)
    mongo_db[predictions.PREDICTIONS].drop()

    result = rebuild.rebuild_bronze(mongo_db, RUN_ID)

    assert _predictions(mongo_db) == collected
    assert result.predictions_deleted == 0
    assert result.predictions_inserted == len(collected)


@pytest.mark.integration
def test_rebuild_reports_what_it_did(mongo_db):
    _collect(mongo_db)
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
    # Two prediction rounds, three predictions in each.
    assert result.raw_predictions == 2
    assert result.predictions_deleted == 6
    assert result.predictions_inserted == 6
    assert result.predictions_unchanged == 0
    assert result.prediction_schema_failures == 0
    assert result.prediction_conflicts == 0


@pytest.mark.integration
def test_rebuild_keeps_the_first_value_of_a_conflict(mongo_db):
    _collect(mongo_db)
    # The first vehicle of 14:32, repeated elsewhere by 14:33.
    vehicle = mongo_db[store.READINGS].find_one(
        {"lineage.snapshot_hr": "14:32", "vehicle_id": "11433"}
    )
    assert vehicle is not None

    rebuild.rebuild_bronze(mongo_db, RUN_ID)

    stored = mongo_db[store.READINGS].find_one({"_id": vehicle["_id"]})
    assert stored == vehicle
    assert stored["lineage"]["snapshot_hr"] == "14:32"


@pytest.mark.integration
def test_rebuild_rebuilds_a_lost_bronze(mongo_db):
    _collect(mongo_db)
    collected = _bronze(mongo_db)
    mongo_db[store.READINGS].drop()

    rebuild.rebuild_bronze(mongo_db, RUN_ID)

    assert _bronze(mongo_db) == collected


@pytest.mark.integration
def test_rebuild_touches_only_its_own_run(mongo_db):
    _collect(mongo_db, run_id="run-a")
    # A later run, a day later: no key in common with run-a.
    _collect(mongo_db, run_id="run-b", start=START + dt.timedelta(days=1))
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
    _collect(mongo_db, run_id="run-a")
    _collect(mongo_db, run_id="run-b")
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
    _collect(mongo_db)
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
