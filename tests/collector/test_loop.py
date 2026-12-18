"""Tests for the collection loop, in simulated time against a fake API."""

from collections.abc import Callable, Iterator
import datetime as dt
import logging
import signal
from typing import Any

import httpx
import pydantic
import pymongo.database
import pymongo.errors
import pytest
import typer.testing

from collector import fake_api
from peabiru import cli
from peabiru import config
from peabiru.collector import api
from peabiru.collector import explode
from peabiru.collector import loop
from peabiru.collector import models
from peabiru.collector import store

FAKE_TOKEN = "fake-token-0123456789abcdef"
RUN_ID = "2026-12-17"
INTERVAL_S = 15
# 14:32:40 in São Paulo: polls at :40 and :55 see hr 14:32, the next two
# see 14:33. The fake API changes positions with hr, so a 1 min run sees two
# distinct contents.
START = dt.datetime(2026, 12, 17, 17, 32, 40, tzinfo=dt.UTC)
# Time each request takes, so the loop has to subtract it from the wait.
REQUEST_S = 0.25
VEHICLES_PER_SNAPSHOT = 50


class MemorySink:
    """In-memory stand-in for Mongo, with the same dedup rules.

    ``failures`` holds exceptions raised by the next calls to ``save`` (or
    ``prepare``), one per call, to simulate Mongo going away.
    """

    def __init__(self) -> None:
        self.raw: dict[str, dict[str, Any]] = {}
        self.readings: dict[tuple[str, dt.datetime], models.Reading] = {}
        self.save_failures: list[Exception] = []
        self.prepare_failures: list[Exception] = []
        self.prepared = 0

    def prepare(self) -> None:
        if self.prepare_failures:
            raise self.prepare_failures.pop(0)
        self.prepared += 1

    def last_content_hash(self, collection_run_id: str) -> str | None:
        docs = [
            d
            for d in self.raw.values()
            if d["collection_run_id"] == collection_run_id
        ]
        if not docs:
            return None
        return max(docs, key=lambda d: d["received_at"])["content_hash"]

    def save(
        self,
        body: dict[str, Any],
        readings: list[models.Reading],
        *,
        collection_run_id: str,
        received_at: dt.datetime,
    ) -> loop.SaveResult:
        if self.save_failures:
            raise self.save_failures.pop(0)
        document = store.raw_snapshot_document(
            body, collection_run_id=collection_run_id, received_at=received_at
        )
        raw_inserted = document["_id"] not in self.raw
        self.raw.setdefault(document["_id"], document)
        inserted = 0
        for reading in readings:
            key = (reading.vehicle_id, reading.captured_at)
            if key not in self.readings:
                self.readings[key] = reading
                inserted += 1
        return loop.SaveResult(
            raw_inserted=raw_inserted,
            readings=store.UpsertResult(
                inserted=inserted,
                unchanged=len(readings) - inserted,
                conflicts=[],
            ),
        )


@pytest.fixture
def clock() -> fake_api.FakeClock:
    return fake_api.FakeClock(START)


@pytest.fixture
def olho_vivo(clock) -> fake_api.FakeApi:
    fake = fake_api.FakeApi(fake_api.AdvancingPositions(clock))
    fake.on_request = lambda request: clock.advance(REQUEST_S)
    return fake


@pytest.fixture
def make_client(olho_vivo, clock) -> Iterator[Callable[[], api.OlhoVivoClient]]:
    clients: list[api.OlhoVivoClient] = []

    def factory() -> api.OlhoVivoClient:
        client = api.OlhoVivoClient(
            pydantic.SecretStr(FAKE_TOKEN),
            transport=httpx.MockTransport(olho_vivo),
            sleep=clock.sleep,
        )
        clients.append(client)
        return client

    yield factory
    for client in clients:
        client.close()


@pytest.fixture
def make_collector(make_client, clock):
    def factory(
        sink,
        *,
        run_id: str = RUN_ID,
        sleep: Callable[[float], None] | None = None,
    ) -> loop.Collector:
        return loop.Collector(
            make_client(),
            sink,
            collection_run_id=run_id,
            interval_s=INTERVAL_S,
            now=clock.now,
            monotonic=clock.monotonic,
            sleep=sleep or clock.sleep,
        )

    return factory


def _hr_count(olho_vivo: fake_api.FakeApi) -> int:
    return olho_vivo.count("/Posicao")


def _body(hr: str, *, p: int = 11433) -> fake_api.Body:
    """A fixture body with a given ``hr``; ``p`` tells contents apart."""
    body = fake_api.fixture_body()
    body["hr"] = hr
    body["l"][0]["vs"][0]["p"] = p
    return body


def _answer_in_order(
    olho_vivo: fake_api.FakeApi, *bodies: fake_api.Body
) -> None:
    """Makes the next polls answer these bodies, one each."""
    olho_vivo.positions_body = iter(bodies).__next__


# Durations and run ids.


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("24h", dt.timedelta(hours=24)),
        ("2h", dt.timedelta(hours=2)),
        ("1m", dt.timedelta(minutes=1)),
        ("90s", dt.timedelta(seconds=90)),
        ("1h30m", dt.timedelta(hours=1, minutes=30)),
        (" 2H ", dt.timedelta(hours=2)),
    ],
)
def test_parse_duration(text, expected):
    assert loop.parse_duration(text) == expected


@pytest.mark.parametrize("text", ["", "2", "h", "-1h", "0s", "2d", "1.5h"])
def test_parse_duration_rejects_bad_values(text):
    with pytest.raises(ValueError):
        loop.parse_duration(text)


def test_default_run_id_is_the_local_date():
    # 01:30 UTC on the 18th is still the 17th in São Paulo.
    now = dt.datetime(2026, 12, 18, 1, 30, tzinfo=dt.UTC)
    assert loop.default_run_id(now) == "2026-12-17"


# The loop, against an in-memory sink.


def test_one_minute_stores_only_new_content(make_collector, olho_vivo, clock):
    sink = MemorySink()
    collector = make_collector(sink)

    cycles = collector.run(dt.timedelta(minutes=1))

    assert cycles == 4
    assert _hr_count(olho_vivo) == 4
    assert sorted(d["hr"] for d in sink.raw.values()) == ["14:32", "14:33"]
    assert len(sink.readings) == 2 * VEHICLES_PER_SNAPSHOT
    assert clock.monotonic() == pytest.approx(60.0)


def test_each_cycle_sleeps_the_rest_of_the_interval(make_collector, clock):
    collector = make_collector(MemorySink())

    collector.run(dt.timedelta(seconds=30))

    # First cycle logs in and polls (2 requests), the second only polls.
    assert clock.sleeps == pytest.approx(
        [INTERVAL_S - 2 * REQUEST_S, INTERVAL_S - REQUEST_S]
    )


def test_last_wait_stops_at_the_deadline(make_collector, clock):
    collector = make_collector(MemorySink())

    cycles = collector.run(dt.timedelta(seconds=20))

    assert cycles == 2
    assert clock.monotonic() == pytest.approx(20.0)


def test_unchanged_content_is_not_saved_again(make_collector):
    sink = MemorySink()
    collector = make_collector(sink)

    first = collector.run_cycle()
    second = collector.run_cycle()

    assert first.stored == 1
    assert second.stored == 0
    assert second.hr == "14:32"
    assert first.new_content is True
    assert second.new_content is False
    assert len(sink.raw) == 1


def test_same_hr_with_other_content_is_saved(make_collector, olho_vivo):
    _answer_in_order(olho_vivo, _body("14:32", p=1), _body("14:32", p=2))
    sink = MemorySink()
    collector = make_collector(sink)

    outcomes = [collector.run_cycle(), collector.run_cycle()]

    assert [o.stored for o in outcomes] == [1, 1]
    assert [d["hr"] for d in sink.raw.values()] == ["14:32", "14:32"]


def test_new_hr_with_the_same_content_is_not_saved(make_collector, olho_vivo):
    _answer_in_order(olho_vivo, _body("14:32"), _body("14:33"))
    sink = MemorySink()
    collector = make_collector(sink)

    outcomes = [collector.run_cycle(), collector.run_cycle()]

    assert [o.stored for o in outcomes] == [1, 0]
    assert outcomes[1].new_content is False
    assert len(sink.raw) == 1


def test_content_that_comes_back_is_saved_again(make_collector, olho_vivo):
    # Only the last stored snapshot counts: A, B, A is three snapshots.
    _answer_in_order(
        olho_vivo,
        _body("14:32", p=1),
        _body("14:32", p=2),
        _body("14:32", p=1),
    )
    sink = MemorySink()
    collector = make_collector(sink)

    assert [collector.run_cycle().stored for _ in range(3)] == [1, 1, 1]
    assert len(sink.raw) == 3


def test_midnight_alone_saves_nothing(make_collector, olho_vivo, clock):
    clock.advance(
        (
            dt.datetime(2026, 12, 18, 2, 59, 50, tzinfo=dt.UTC) - START
        ).total_seconds()
    )
    _answer_in_order(
        olho_vivo,
        _body("23:59", p=1),
        _body("00:00", p=1),
        _body("00:00", p=2),
    )
    sink = MemorySink()
    collector = make_collector(sink)

    outcomes = []
    for _ in range(3):
        outcomes.append(collector.run_cycle())
        clock.advance(INTERVAL_S)

    assert [o.stored for o in outcomes] == [1, 0, 1]
    assert [d["hr_at"].isoformat() for d in sink.raw.values()] == [
        "2026-12-18T02:59:00+00:00",
        "2026-12-18T03:00:00+00:00",
    ]


@pytest.mark.parametrize(
    "body",
    [
        {"hr": "14:32"},
        {"hr": "14:32", "l": None},
        {"hr": "14:32", "l": "broken"},
        {"hr": "14:32", "l": ["broken", {"vs": 1}]},
        {"Message": "unexpected"},
    ],
)
def test_malformed_lines_go_to_raw_and_do_not_stop_the_cycle(
    make_collector, olho_vivo, body
):
    _answer_in_order(olho_vivo, _body("14:32"), body, body, _body("14:32"))
    sink = MemorySink()
    collector = make_collector(sink)

    outcomes = [collector.run_cycle() for _ in range(4)]

    assert [o.stored for o in outcomes] == [1, 1, 0, 1]
    assert outcomes[1].schema_failures > 0
    assert [d["body"] for d in sink.raw.values()][1] == body


def test_stop_request_mid_cycle_finishes_the_cycle(
    make_collector, olho_vivo, clock
):
    sink = MemorySink()
    collector = make_collector(sink)
    handler = loop.stop_handler(collector)

    def stop_during_second_poll(request: httpx.Request) -> None:
        clock.advance(REQUEST_S)
        if _hr_count(olho_vivo) == 2:
            handler(signal.SIGTERM, None)

    olho_vivo.on_request = stop_during_second_poll

    cycles = collector.run()

    assert cycles == 2
    assert _hr_count(olho_vivo) == 2
    assert collector.stop_requested
    # The second poll was handled: its body was compared and nothing was cut.
    assert len(sink.raw) == 1
    assert len(clock.sleeps) == 1


def test_stop_request_during_the_wait_ends_without_another_cycle(
    make_collector, olho_vivo, clock
):
    def sleep_then_stop(seconds: float) -> None:
        clock.sleep(seconds)
        collector.request_stop()

    collector = make_collector(MemorySink(), sleep=sleep_then_stop)

    assert collector.run(dt.timedelta(hours=24)) == 1
    assert _hr_count(olho_vivo) == 1


def test_install_signal_handlers_handles_sigterm_and_restores(make_collector):
    collector = make_collector(MemorySink())
    before = signal.getsignal(signal.SIGTERM)

    with loop.signal_handlers(collector):
        handler = signal.getsignal(signal.SIGTERM)
        assert callable(handler)
        assert signal.getsignal(signal.SIGINT) is handler
        handler(signal.SIGTERM, None)
        assert collector.stop_requested

    assert signal.getsignal(signal.SIGTERM) is before


def test_restart_reads_the_last_content_from_the_sink(make_collector):
    sink = MemorySink()
    make_collector(sink).run(dt.timedelta(seconds=15))
    assert len(sink.raw) == 1

    # Same run id, new process: the first poll repeats the same content.
    restarted = make_collector(sink)
    outcome = restarted.run_cycle()

    assert outcome.hr == "14:32"
    assert outcome.stored == 0
    assert len(sink.raw) == 1


def test_restart_saves_other_content_of_the_same_hr(make_collector, olho_vivo):
    _answer_in_order(olho_vivo, _body("14:32", p=1), _body("14:32", p=2))
    sink = MemorySink()
    make_collector(sink).run_cycle()

    outcome = make_collector(sink).run_cycle()

    assert outcome.stored == 1
    assert len(sink.raw) == 2


def test_mongo_down_is_logged_and_retried(make_collector, caplog):
    sink = MemorySink()
    sink.save_failures = [
        pymongo.errors.AutoReconnect("connection refused"),
        pymongo.errors.ServerSelectionTimeoutError("no servers"),
    ]
    collector = make_collector(sink)
    caplog.set_level(logging.WARNING, logger=loop.__name__)

    # Back to back, so all three polls see the same content.
    first = collector.run_cycle()
    second = collector.run_cycle()
    third = collector.run_cycle()

    assert first.error is not None
    assert first.stored == 0
    assert first.pending == 1
    assert second.error is not None
    assert third.error is None
    # The snapshot that failed is kept and stored once Mongo is back.
    assert third.stored == 1
    assert third.pending == 0
    assert [d["hr"] for d in sink.raw.values()] == ["14:32"]
    assert "AutoReconnect" in caplog.text
    assert "ServerSelectionTimeoutError" in caplog.text


def test_snapshot_queued_while_mongo_is_down_is_not_lost(make_collector, clock):
    sink = MemorySink()
    sink.save_failures = [pymongo.errors.AutoReconnect("down")] * 3
    collector = make_collector(sink)

    collector.run(dt.timedelta(seconds=75))

    # hr 14:32 failed twice and 14:33 once; all made it in the end.
    assert sorted(d["hr"] for d in sink.raw.values()) == ["14:32", "14:33"]
    assert len(sink.readings) == 2 * VEHICLES_PER_SNAPSHOT


def test_mongo_down_at_start_retries_prepare(make_collector, olho_vivo):
    sink = MemorySink()
    sink.prepare_failures = [pymongo.errors.AutoReconnect("down")]
    collector = make_collector(sink)

    first = collector.run_cycle()
    second = collector.run_cycle()

    assert first.error is not None
    assert not first.polled
    assert _hr_count(olho_vivo) == 1
    assert second.polled
    assert second.stored == 1
    assert sink.prepared == 1


def test_api_error_does_not_stop_the_loop(make_collector, olho_vivo, caplog):
    olho_vivo.positions_script = [
        lambda request: httpx.Response(200, content=b"not json")
    ]
    sink = MemorySink()
    collector = make_collector(sink)
    caplog.set_level(logging.WARNING, logger=loop.__name__)

    cycles = collector.run(dt.timedelta(seconds=30))

    assert cycles == 2
    assert len(sink.raw) == 1
    assert "InvalidResponseError" in caplog.text
    assert FAKE_TOKEN not in caplog.text


def test_api_unavailable_does_not_stop_the_loop(make_collector, olho_vivo):
    olho_vivo.positions_script = [lambda request: httpx.Response(503)] * 5
    sink = MemorySink()
    collector = make_collector(sink)

    first = collector.run_cycle()
    second = collector.run_cycle()

    assert isinstance(first.error, str)
    assert "ApiUnavailableError" in first.error
    assert second.stored == 1


def test_null_positions_do_not_lose_the_cycle(make_collector, olho_vivo):
    olho_vivo.positions_script = [
        lambda request: httpx.Response(200, content=b"null")
    ]

    outcome = make_collector(MemorySink()).run_cycle()

    assert outcome.error is None
    assert outcome.stored == 1


def test_bad_vehicles_are_left_out_and_logged(
    make_collector, olho_vivo, caplog
):
    body = fake_api.fixture_body()
    body["l"][0]["vs"][0]["py"] = "north"
    olho_vivo.positions_body = body
    sink = MemorySink()
    caplog.set_level(logging.WARNING, logger=loop.__name__)

    outcome = make_collector(sink).run_cycle()

    assert outcome.stored == 1
    assert outcome.schema_failures == 1
    assert len(sink.readings) == VEHICLES_PER_SNAPSHOT - 1
    assert "schema" in caplog.text


# The loop against real Mongo.


@pytest.mark.integration
def test_one_minute_against_mongo(make_collector, mongo_db, olho_vivo):
    sink = loop.MongoSink(mongo_db)

    make_collector(sink).run(dt.timedelta(minutes=1))

    raw = list(mongo_db[store.RAW_SNAPSHOTS].find().sort("hr_at", 1))
    assert [d["hr"] for d in raw] == ["14:32", "14:33"]
    assert {d["collection_run_id"] for d in raw} == {RUN_ID}
    readings = list(mongo_db[store.READINGS].find())
    assert len(readings) == 2 * VEHICLES_PER_SNAPSHOT
    raw_ids = {d["_id"] for d in raw}
    assert {r["lineage"]["snapshot_id"] for r in readings} == raw_ids


@pytest.mark.integration
def test_restart_with_same_run_id_against_mongo(
    make_collector, mongo_db, olho_vivo, clock
):
    make_collector(loop.MongoSink(mongo_db)).run(dt.timedelta(seconds=15))
    assert mongo_db[store.RAW_SNAPSHOTS].count_documents({}) == 1

    # A new sink and collector: nothing kept in memory between the runs.
    sink = loop.MongoSink(mongo_db)
    (stored,) = mongo_db[store.RAW_SNAPSHOTS].find()
    assert sink.last_content_hash(RUN_ID) == stored["content_hash"]
    assert sink.last_content_hash("another-run") is None
    restarted = make_collector(sink)
    first = restarted.run_cycle()
    assert first.hr == "14:32"
    assert first.stored == 0
    clock.advance(INTERVAL_S)
    restarted.run(dt.timedelta(seconds=30))

    raw = list(mongo_db[store.RAW_SNAPSHOTS].find().sort("hr_at", 1))
    assert [d["hr"] for d in raw] == ["14:32", "14:33"]
    assert mongo_db[store.READINGS].count_documents({}) == (
        2 * VEHICLES_PER_SNAPSHOT
    )


@pytest.mark.integration
def test_several_snapshots_per_minute_against_mongo(
    make_collector, mongo_db, olho_vivo, clock
):
    olho_vivo.positions_body = fake_api.AdvancingPositions(clock, refresh_s=15)

    make_collector(loop.MongoSink(mongo_db)).run(dt.timedelta(minutes=1))

    raw = list(mongo_db[store.RAW_SNAPSHOTS].find().sort("received_at", 1))
    assert [d["hr"] for d in raw] == ["14:32", "14:32", "14:33", "14:33"]
    for document in raw:
        assert document["_id"] == explode.snapshot_id(
            RUN_ID, document["received_at"]
        )
        assert mongo_db[store.READINGS].count_documents(
            {"lineage.snapshot_id": document["_id"]}
        )


@pytest.mark.integration
def test_resume_over_a_database_of_the_old_version(
    make_collector, mongo_db, olho_vivo
):
    # Until 2026-12-18: one snapshot per hr, id from hr, no content hash.
    raw = mongo_db[store.RAW_SNAPSHOTS]
    raw.create_index(
        [("collection_run_id", 1), ("hr_at", 1)],
        unique=True,
        partialFilterExpression={"hr_at": {"$type": "date"}},
    )
    raw.insert_one(
        {
            "_id": f"{RUN_ID}:2026-12-17T14:32",
            "collection_run_id": RUN_ID,
            "hr": "14:32",
            "hr_at": dt.datetime(2026, 12, 17, 17, 32, tzinfo=dt.UTC),
            "received_at": START - dt.timedelta(seconds=15),
            "body": _body("14:32", p=1),
        }
    )
    _answer_in_order(
        olho_vivo, _body("14:32", p=2), _body("14:32", p=2), _body("14:32")
    )
    collector = make_collector(loop.MongoSink(mongo_db))

    outcomes = [collector.run_cycle() for _ in range(3)]

    assert [o.error for o in outcomes] == [None] * 3
    assert [o.stored for o in outcomes] == [1, 0, 1]
    assert raw.count_documents({"hr": "14:32"}) == 3


@pytest.mark.integration
def test_mongo_down_mid_cycle_against_mongo(
    make_collector, mongo_db, monkeypatch, caplog
):
    real_upsert = store.upsert_readings
    calls = {"n": 0}

    def flaky_upsert(db: pymongo.database.Database, readings) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            raise pymongo.errors.AutoReconnect("connection reset")
        return real_upsert(db, readings)

    monkeypatch.setattr(store, "upsert_readings", flaky_upsert)
    caplog.set_level(logging.WARNING, logger=loop.__name__)
    collector = make_collector(loop.MongoSink(mongo_db))

    first = collector.run_cycle()
    second = collector.run_cycle()

    # Raw went in before the failure; the retry adds bronze, no duplicate.
    assert first.error is not None
    assert second.stored == 1
    assert mongo_db[store.RAW_SNAPSHOTS].count_documents({}) == 1
    assert mongo_db[store.READINGS].count_documents({}) == VEHICLES_PER_SNAPSHOT
    assert "AutoReconnect" in caplog.text


# The command line.


def test_collect_rejects_a_bad_duration():
    result = typer.testing.CliRunner().invoke(
        cli.app, ["collect", "--duration", "x"]
    )

    assert result.exit_code != 0
    assert "duration" in result.output.lower()


def test_collect_wires_settings_into_the_loop(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SPTRANS_TOKEN", FAKE_TOKEN)
    monkeypatch.setenv("POLL_INTERVAL_S", "7")
    seen: dict[str, Any] = {}

    def fake_collect(settings, *, collection_run_id, duration, resume):
        seen.update(
            settings=settings,
            run_id=collection_run_id,
            duration=duration,
            resume=resume,
        )
        return 3

    monkeypatch.setattr(loop, "collect", fake_collect)

    result = typer.testing.CliRunner().invoke(
        cli.app, ["collect", "--duration", "2h", "--run-id", "test-run"]
    )

    assert result.exit_code == 0, result.output
    assert seen["run_id"] == "test-run"
    assert seen["duration"] == dt.timedelta(hours=2)
    assert seen["resume"] is False
    assert seen["settings"].poll_interval_s == 7
    assert FAKE_TOKEN not in result.output


def test_collect_defaults_to_the_local_date(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SPTRANS_TOKEN", FAKE_TOKEN)
    seen: dict[str, Any] = {}
    monkeypatch.setattr(
        loop,
        "collect",
        lambda settings, *, collection_run_id, duration, resume: seen.update(
            run_id=collection_run_id, duration=duration
        ),
    )

    result = typer.testing.CliRunner().invoke(cli.app, ["collect"])

    assert result.exit_code == 0, result.output
    assert seen["run_id"] == loop.default_run_id()
    assert seen["duration"] is None


@pytest.mark.parametrize("run_id", [[], ["--run-id", ""]])
def test_collect_resume_needs_a_run_id(monkeypatch, run_id):
    # The default id is today's date: after midnight a restart would begin
    # another run instead of resuming.
    monkeypatch.setattr(loop, "collect", lambda *a, **k: pytest.fail("ran"))

    result = typer.testing.CliRunner().invoke(
        cli.app, ["collect", "--duration", "2h", "--resume", *run_id]
    )

    assert result.exit_code == 2
    assert "run-id" in result.output


@pytest.mark.integration
def test_remaining_duration_counts_from_the_first_snapshot(
    make_collector, mongo_db, clock
):
    two_hours = dt.timedelta(hours=2)

    def remaining() -> dt.timedelta:
        return loop.remaining_duration(
            mongo_db, RUN_ID, two_hours, now=clock.now()
        )

    assert remaining() == two_hours

    make_collector(loop.MongoSink(mongo_db)).run(dt.timedelta(minutes=1))
    make_collector(loop.MongoSink(mongo_db), run_id="other").run_cycle()
    clock.advance(30 * 60)

    first = mongo_db[store.RAW_SNAPSHOTS].find_one(
        {"collection_run_id": RUN_ID}, sort=[("received_at", 1)]
    )
    assert first is not None
    assert remaining() == first["received_at"] + two_hours - clock.now()

    clock.advance(2 * 60 * 60)
    assert remaining() < dt.timedelta(0)


@pytest.mark.parametrize(
    ("resume", "left", "ran_for"),
    [
        (True, dt.timedelta(minutes=40), [dt.timedelta(minutes=40)]),
        (True, dt.timedelta(seconds=-5), []),
        (False, dt.timedelta(seconds=-5), [dt.timedelta(hours=2)]),
    ],
    ids=["interrupted", "finished", "not resuming"],
)
def test_collect_resume_runs_only_the_time_left(  # noqa: PLR0913, PLR0917
    monkeypatch, tmp_path, caplog, resume, left, ran_for
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SPTRANS_TOKEN", FAKE_TOKEN)
    caplog.set_level(logging.INFO, logger=loop.__name__)
    durations: list[dt.timedelta | None] = []
    monkeypatch.setattr(
        loop.Collector,
        "run",
        lambda self, duration: durations.append(duration) or 1,
    )
    monkeypatch.setattr(loop, "remaining_duration", lambda *a, **k: left)

    loop.collect(
        config.Settings(),
        collection_run_id=RUN_ID,
        duration=dt.timedelta(hours=2),
        resume=resume,
    )

    assert durations == ran_for
    assert ("already complete" in caplog.text) == (ran_for == [])


def test_readings_per_snapshot_matches_the_fixture():
    body = fake_api.fixture_body()
    result = explode.explode(body, collection_run_id=RUN_ID, received_at=START)
    assert len(result.readings) == VEHICLES_PER_SNAPSHOT
