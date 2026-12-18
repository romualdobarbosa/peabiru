"""Tests for arrival predictions: API call, explosion, storage and cadence."""

from collections.abc import Callable, Iterator
import datetime as dt
import itertools
import logging
from typing import Any

import httpx
import pydantic
import pymongo.errors
import pytest

from collector import fake_api
from peabiru import config
from peabiru.collector import api
from peabiru.collector import explode
from peabiru.collector import loop
from peabiru.collector import predictions
from peabiru.collector import store

FAKE_TOKEN = "fake-token-0123456789abcdef"
RUN_ID = "2026-12-17"
INTERVAL_S = 15
# 14:32:40 in São Paulo, as in test_loop.
START = dt.datetime(2026, 12, 17, 17, 32, 40, tzinfo=dt.UTC)
REQUEST_S = 0.25
ROUTE = fake_api.PREDICTIONS_ROUTE
ROUTE_CODE = fake_api.PREDICTIONS_ROUTE_CODE
# Direction 1 of the same route, also in the positions fixture.
OTHER_ROUTE_CODE = 609
TARGET = predictions.RouteDirection(ROUTE, ROUTE_CODE, 2)
RECEIVED_AT = fake_api.PREDICTIONS_RECEIVED_AT
PREDICTIONS_PER_BODY = 57


def raw_doc(
    body: fake_api.Body | None = None,
    *,
    received_at: dt.datetime = RECEIVED_AT,
    target: predictions.RouteDirection = TARGET,
) -> dict[str, Any]:
    return predictions.raw_document(
        fake_api.predictions_fixture_body() if body is None else body,
        collection_run_id=RUN_ID,
        target=target,
        received_at=received_at,
    )


class MemorySink:
    """In-memory stand-in for the predictions in Mongo."""

    def __init__(self) -> None:
        self.raw: dict[str, dict[str, Any]] = {}
        self.predictions: dict[str, predictions.Prediction] = {}
        self.save_failures: list[Exception] = []
        self.prepared = 0

    def prepare(self) -> None:
        self.prepared += 1

    def save(
        self,
        raw_document: dict[str, Any],
        items: list[predictions.Prediction],
    ) -> predictions.SaveResult:
        if self.save_failures:
            raise self.save_failures.pop(0)
        raw_inserted = raw_document["_id"] not in self.raw
        self.raw.setdefault(raw_document["_id"], raw_document)
        inserted = 0
        for item in items:
            key = predictions.prediction_document(item)["_id"]
            if key not in self.predictions:
                self.predictions[key] = item
                inserted += 1
        return predictions.SaveResult(
            raw_inserted=raw_inserted,
            predictions=store.UpsertResult(
                inserted=inserted,
                unchanged=len(items) - inserted,
                conflicts=[],
            ),
        )


class NullSink:
    """Positions sink that keeps nothing; these tests look at predictions."""

    def prepare(self) -> None:
        pass

    def last_content_hash(self, collection_run_id: str) -> str | None:
        return None

    def save(self, body, readings, *, collection_run_id, received_at):
        return loop.SaveResult(
            raw_inserted=True,
            readings=store.UpsertResult(
                inserted=len(readings), unchanged=0, conflicts=[]
            ),
        )


@pytest.fixture
def clock() -> fake_api.FakeClock:
    return fake_api.FakeClock(START)


@pytest.fixture
def olho_vivo(clock) -> fake_api.FakeApi:
    fake = fake_api.FakeApi(
        fake_api.AdvancingPositions(clock),
        fake_api.AdvancingPredictions(clock),
    )
    fake.on_request = lambda request: clock.advance(REQUEST_S)
    return fake


@pytest.fixture
def client(olho_vivo, clock) -> Iterator[api.OlhoVivoClient]:
    with api.OlhoVivoClient(
        pydantic.SecretStr(FAKE_TOKEN),
        transport=httpx.MockTransport(olho_vivo),
        sleep=clock.sleep,
    ) as client:
        yield client


@pytest.fixture
def make_collector(client, clock):
    def factory(
        prediction_sink: Any,
        *,
        routes: list[str] | None = None,
        reserve_s: float = api.REQUEST_TIMEOUT_S,
    ) -> loop.Collector:
        poller = predictions.Poller(
            client,
            prediction_sink,
            routes=[ROUTE] if routes is None else routes,
            collection_run_id=RUN_ID,
            now=clock.now,
            monotonic=clock.monotonic,
            reserve_s=reserve_s,
        )
        return loop.Collector(
            client,
            NullSink(),
            collection_run_id=RUN_ID,
            interval_s=INTERVAL_S,
            now=clock.now,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
            prediction_poller=poller,
        )

    return factory


def prediction_calls(olho_vivo: fake_api.FakeApi) -> list[int]:
    return [
        int(r.url.params["codigoLinha"])
        for r in olho_vivo.requests
        if r.url.path.endswith("/Previsao/Linha")
    ]


# The API call.


def test_get_line_predictions_sends_the_route_code(client, olho_vivo):
    body = client.get_line_predictions(ROUTE_CODE)

    assert body["ps"]
    assert prediction_calls(olho_vivo) == [ROUTE_CODE]
    assert olho_vivo.count("/Login/Autenticar") == 1


def test_get_line_predictions_logs_in_again_on_401(client, olho_vivo):
    client.get_line_predictions(ROUTE_CODE)
    olho_vivo.predictions_script.append(
        lambda request: httpx.Response(401, json={"Message": "denied"})
    )

    client.get_line_predictions(ROUTE_CODE)

    assert olho_vivo.count("/Login/Autenticar") == 2


def test_get_line_predictions_does_not_retry_null(client, olho_vivo, clock):
    # Only /Posicao retries null; a wait here would hold the next poll back.
    olho_vivo.predictions_script.append(
        lambda request: httpx.Response(200, content=b"null")
    )

    with pytest.raises(api.InvalidResponseError, match="/Previsao/Linha"):
        client.get_line_predictions(ROUTE_CODE)

    assert prediction_calls(olho_vivo) == [ROUTE_CODE]
    assert clock.sleeps == []


def test_single_try_policy_does_not_retry(client, olho_vivo, clock):
    client.get_line_predictions(ROUTE_CODE)
    olho_vivo.predictions_script.append(lambda request: httpx.Response(503))

    with pytest.raises(api.ApiUnavailableError):
        client.get_line_predictions(
            ROUTE_CODE, retry_policy=predictions.SINGLE_TRY
        )

    assert prediction_calls(olho_vivo) == [ROUTE_CODE, ROUTE_CODE]
    assert clock.sleeps == []


# Route directions from /Posicao.


def test_route_directions_finds_both_directions_of_the_routes():
    body = fake_api.fixture_body()

    found = predictions.route_directions(body, [ROUTE])

    assert found == {
        predictions.RouteDirection(ROUTE, OTHER_ROUTE_CODE, 1),
        predictions.RouteDirection(ROUTE, ROUTE_CODE, 2),
    }


def test_route_directions_skips_other_routes_and_bad_lines():
    body = fake_api.fixture_body()
    body["l"].append({"c": ROUTE, "cl": "not a number", "sl": 1})
    body["l"].append("garbage")

    assert predictions.route_directions(body, ["N302-11"]) == {
        predictions.RouteDirection("N302-11", 35104, 2)
    }
    assert predictions.route_directions(body, []) == set()
    assert predictions.route_directions({"hr": "14:32"}, [ROUTE]) == set()


# Raw document and explosion.


def test_raw_document_keys_on_run_route_code_and_reception():
    doc = raw_doc()

    assert doc["_id"] == f"{RUN_ID}:{ROUTE_CODE}:2026-12-18T14:40:50.110Z"
    assert doc["route"] == ROUTE
    assert doc["route_code"] == ROUTE_CODE
    assert doc["direction"] == 2
    assert doc["hr_at"] == dt.datetime(2026, 12, 18, 14, 40, tzinfo=dt.UTC)
    assert doc["body"] == fake_api.predictions_fixture_body()


def test_raw_document_with_bad_hr_is_kept():
    body = fake_api.predictions_fixture_body() | {"hr": "14h32"}

    doc = raw_doc(body)

    assert doc["_id"] == f"{RUN_ID}:{ROUTE_CODE}:2026-12-18T14:40:50.110Z"
    assert doc["hr_at"] is None


def test_explode_gives_one_prediction_per_vehicle_and_stop():
    doc = raw_doc()

    result = predictions.explode_answer(doc)

    assert result.failures == []
    assert len(result.predictions) == PREDICTIONS_PER_BODY
    first = result.predictions[0]
    assert first.vehicle_id == "64701"
    assert first.stop_id == 260016780
    assert first.stop_name == ""
    assert first.stop_location.coordinates == (-46.661572, -23.55713)
    assert first.route == ROUTE
    assert first.route_code == ROUTE_CODE
    assert first.direction == 2
    assert first.queried_at == RECEIVED_AT
    assert first.arrival_at == dt.datetime(2026, 12, 18, 14, 50, tzinfo=dt.UTC)
    assert first.captured_at == dt.datetime(
        2026, 12, 18, 14, 40, 14, tzinfo=dt.UTC
    )
    assert first.accessible is True
    assert first.location.coordinates == (
        -46.65023333333333,
        -23.548379999999998,
    )
    assert first.lineage.snapshot_id == doc["_id"]
    assert first.lineage.snapshot_hr == "11:40"
    assert first.lineage.collection_run_id == RUN_ID


def test_explode_keeps_predictions_of_a_stop_with_null_name():
    body = fake_api.predictions_fixture_body()
    body["ps"][0]["np"] = None

    result = predictions.explode_answer(raw_doc(body))

    assert result.failures == []
    assert len(result.predictions) == PREDICTIONS_PER_BODY
    assert result.predictions[0].stop_name == ""


def test_prediction_document_id_is_the_natural_key():
    prediction = predictions.explode_answer(raw_doc()).predictions[0]

    document = predictions.prediction_document(prediction)

    assert document["_id"] == "64701@260016780@2026-12-18T14:40:50.110Z"
    assert document["location"] == {
        "type": "Point",
        "coordinates": [-46.65023333333333, -23.548379999999998],
    }


@pytest.mark.parametrize(
    ("hr", "t", "received_at", "expected"),
    [
        # Arrival after midnight, predicted before it.
        (
            "23:55",
            "00:10",
            dt.datetime(2026, 12, 18, 2, 55, 20, tzinfo=dt.UTC),
            dt.datetime(2026, 12, 18, 3, 10, tzinfo=dt.UTC),
        ),
        # A late bus: arrival a little before hr, across midnight.
        (
            "00:02",
            "23:59",
            dt.datetime(2026, 12, 18, 3, 2, 10, tzinfo=dt.UTC),
            dt.datetime(2026, 12, 18, 2, 59, tzinfo=dt.UTC),
        ),
        # Query received just after midnight, hr still 23:59.
        (
            "23:59",
            "00:04",
            dt.datetime(2026, 12, 18, 3, 0, 5, tzinfo=dt.UTC),
            dt.datetime(2026, 12, 18, 3, 4, tzinfo=dt.UTC),
        ),
    ],
)
def test_arrival_gets_the_right_day_around_midnight(
    hr, t, received_at, expected
):
    body = fake_api.predictions_fixture_body()
    body["hr"] = hr
    body["ps"][0]["vs"][0]["t"] = t

    result = predictions.explode_answer(raw_doc(body, received_at=received_at))

    assert result.predictions[0].arrival_at == expected


def test_bad_vehicle_and_bad_stop_are_failures_others_go_through():
    body = fake_api.predictions_fixture_body()
    body["ps"][0]["vs"][1]["t"] = "soon"
    body["ps"][1]["cp"] = "not a stop"

    result = predictions.explode_answer(raw_doc(body))

    # One bad vehicle, and the bad stop fails for each of its two vehicles.
    assert len(result.predictions) == PREDICTIONS_PER_BODY - 3
    reasons = sorted(f.reason for f in result.failures)
    assert len(reasons) == 3
    assert reasons[0].startswith("stop.cp:")
    assert reasons[1].startswith("stop.cp:")
    assert reasons[2].startswith("vehicle.t:")


def test_bad_response_is_one_failure():
    result = predictions.explode_answer(raw_doc({"hr": "14h32", "ps": []}))

    assert result.predictions == []
    assert [f.scope for f in result.failures] == ["response"]


def test_empty_response_gives_nothing():
    result = predictions.explode_answer(raw_doc({"hr": "14:32", "ps": []}))

    assert result.predictions == []
    assert result.failures == []


# The real answer.


def test_real_answer_validates_whole():
    body = fake_api.predictions_fixture_body()
    stops = {stop["cp"]: stop for stop in body["ps"]}

    result = predictions.explode_answer(raw_doc(body))

    assert result.failures == []
    assert len(result.predictions) == sum(len(s["vs"]) for s in body["ps"])
    assert any(stop["vs"] == [] for stop in body["ps"])
    for item in result.predictions:
        # SPTrans leaves many stop names empty; bronze keeps them so.
        assert item.stop_name == stops[item.stop_id]["np"]
        # Arrivals only have minutes, so compare with the query's minute.
        assert item.arrival_at >= item.queried_at.replace(
            second=0, microsecond=0
        )
        assert item.captured_at <= RECEIVED_AT
    assert "" in {item.stop_name for item in result.predictions}


def test_vehicle_ids_match_between_the_two_real_answers():
    # ``p`` is a number in /Posicao and a string in /Previsao/Linha.
    positions = fake_api.fixture_body()
    answer = fake_api.predictions_fixture_body()
    assert isinstance(positions["l"][0]["vs"][0]["p"], int)
    assert isinstance(answer["ps"][0]["vs"][0]["p"], str)

    readings = explode.explode(
        positions,
        collection_run_id=RUN_ID,
        received_at=fake_api.FIXTURE_RECEIVED_AT,
    ).readings
    on_route = {r.vehicle_id for r in readings if r.route_code == ROUTE_CODE}
    predicted = predictions.explode_answer(raw_doc(answer)).predictions

    assert {p.vehicle_id for p in predicted} <= on_route


# Cadence inside the collection loop.


def test_predictions_every_60_s_for_each_direction(make_collector, olho_vivo):
    sink = MemorySink()

    cycles = make_collector(sink).run(dt.timedelta(minutes=3))

    assert cycles == 12
    calls = prediction_calls(olho_vivo)
    # Three rounds (0 s, 60 s, 120 s), both directions in each.
    assert len(calls) == 6
    assert set(calls) == {ROUTE_CODE, OTHER_ROUTE_CODE}
    assert len(sink.raw) == 6
    assert len(sink.predictions) == 3 * PREDICTIONS_PER_BODY
    assert olho_vivo.count("/Posicao") == 12


def test_rounds_start_60_s_apart(make_collector, olho_vivo, clock):
    starts: list[float] = []
    olho_vivo.on_request = lambda request: (
        starts.append(clock.monotonic())
        if request.url.params.get("codigoLinha") == str(ROUTE_CODE)
        else None,
        clock.advance(REQUEST_S),
    )

    make_collector(MemorySink()).run(dt.timedelta(minutes=3))

    gaps = [b - a for a, b in itertools.pairwise(starts)]
    assert gaps == [pytest.approx(60, abs=1)] * 2


def test_empty_route_list_turns_predictions_off(make_collector, olho_vivo):
    sink = MemorySink()

    make_collector(sink, routes=[]).run(dt.timedelta(minutes=2))

    assert prediction_calls(olho_vivo) == []
    assert sink.raw == {}
    assert olho_vivo.count("/Posicao") == 8


def test_no_poller_means_no_predictions(client, clock, olho_vivo):
    collector = loop.Collector(
        client,
        NullSink(),
        collection_run_id=RUN_ID,
        interval_s=INTERVAL_S,
        now=clock.now,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
    )

    collector.run(dt.timedelta(minutes=1))

    assert prediction_calls(olho_vivo) == []


@pytest.mark.parametrize(
    "answer",
    [httpx.Response(500), httpx.Response(200, content=b"null")],
    ids=["500", "null"],
)
def test_api_error_on_predictions_does_not_touch_positions(
    make_collector, olho_vivo, clock, caplog, answer
):
    caplog.set_level(logging.WARNING)
    olho_vivo.predictions_script.extend([lambda request: answer] * 2)
    sink = MemorySink()

    collector = make_collector(sink)
    outcomes = [collector.run_cycle()]
    clock.advance(INTERVAL_S)
    outcomes.append(collector.run_cycle())

    # The first round failed for both directions, positions did not.
    assert all(o.error is None for o in outcomes)
    assert all(o.polled for o in outcomes)
    assert sink.raw == {}
    assert "/Previsao/Linha" in caplog.text
    # No backoff waits: a failed prediction is retried next round.
    assert clock.sleeps == []

    clock.advance(60)
    collector.run_cycle()
    assert len(sink.raw) == 2


def test_mongo_error_on_predictions_does_not_stop_the_loop(
    make_collector, olho_vivo, caplog
):
    caplog.set_level(logging.WARNING)
    sink = MemorySink()
    sink.save_failures.append(pymongo.errors.AutoReconnect("down"))

    make_collector(sink).run(dt.timedelta(minutes=2))

    assert "AutoReconnect" in caplog.text
    # Lost one direction of the first round only.
    assert len(sink.raw) == 3
    assert olho_vivo.count("/Posicao") == 8


def test_slow_predictions_spread_over_cycles_and_keep_the_poll_on_time(
    make_collector, olho_vivo, clock
):
    def slow(request: httpx.Request) -> None:
        if request.url.path.endswith("/Previsao/Linha"):
            clock.advance(6)
        else:
            clock.advance(REQUEST_S)

    olho_vivo.on_request = slow
    collector = make_collector(MemorySink())

    first = collector.run_cycle()
    after_first = clock.monotonic()
    clock.advance(INTERVAL_S - after_first)
    second = collector.run_cycle()

    # 15 s interval minus 10 s reserve: the second direction waits for the
    # next cycle instead of pushing the next poll back.
    assert first.predictions_stored == 1
    assert after_first < INTERVAL_S
    assert second.predictions_stored == 1
    assert len(prediction_calls(olho_vivo)) == 2


def test_predictions_run_at_the_default_poll_interval(client, olho_vivo, clock):
    interval_s = config.Settings.model_fields["poll_interval_s"].default
    sink = MemorySink()
    poller = predictions.Poller(
        client,
        sink,
        routes=[ROUTE],
        collection_run_id=RUN_ID,
        now=clock.now,
        monotonic=clock.monotonic,
    )
    poller.learn(fake_api.fixture_body())
    start = clock.monotonic()
    clock.advance(3)  # /Posicao and Mongo take their share of the cycle.

    poller.poll(start, start + interval_s)

    assert len(sink.raw) == 2


def test_prediction_call_times_out_within_the_reserve(client, olho_vivo, clock):
    timeouts = []
    olho_vivo.on_request = lambda request: timeouts.append(
        (request.url.path, request.extensions["timeout"]["read"])
    )
    poller = predictions.Poller(
        client,
        MemorySink(),
        routes=[ROUTE],
        collection_run_id=RUN_ID,
        now=clock.now,
        monotonic=clock.monotonic,
    )
    poller.learn(fake_api.fixture_body())

    poller.poll(0, clock.monotonic() + 60)

    calls = [t for path, t in timeouts if path.endswith("/Previsao/Linha")]
    assert calls == [predictions.CALL_TIMEOUT_S] * 2


def test_cycle_outcome_counts_stored_predictions(make_collector):
    outcome = make_collector(MemorySink()).run_cycle()

    assert outcome.predictions_stored == 2


def test_predictions_wait_until_a_direction_is_known(make_collector, olho_vivo):
    # Every try of the first poll fails (five, the default policy).
    olho_vivo.positions_script.extend([lambda request: httpx.Response(503)] * 5)
    sink = MemorySink()
    collector = make_collector(sink)

    first = collector.run_cycle()
    second = collector.run_cycle()

    assert first.error is not None
    assert first.predictions_stored == 0
    assert second.predictions_stored == 2


# Against real Mongo.


@pytest.mark.integration
def test_mongo_sink_is_idempotent(mongo_db):
    sink = predictions.MongoSink(mongo_db)
    sink.prepare()
    doc = raw_doc()
    items = predictions.explode_answer(doc).predictions

    first = sink.save(doc, items)
    repeated = raw_doc()
    repeated_items = predictions.explode_answer(repeated).predictions
    again = sink.save(repeated, repeated_items)

    assert first.raw_inserted
    assert first.predictions.inserted == PREDICTIONS_PER_BODY
    assert not again.raw_inserted
    assert again.predictions.inserted == 0
    assert again.predictions.unchanged == PREDICTIONS_PER_BODY
    assert mongo_db[predictions.RAW_PREDICTIONS].count_documents({}) == 1
    assert (
        mongo_db[predictions.PREDICTIONS].count_documents({})
        == PREDICTIONS_PER_BODY
    )


@pytest.mark.integration
def test_mongo_sink_keeps_the_first_value_of_a_conflict(mongo_db):
    sink = predictions.MongoSink(mongo_db)
    sink.prepare()
    sink.save(raw_doc(), predictions.explode_answer(raw_doc()).predictions)
    changed = fake_api.predictions_fixture_body()
    changed["ps"][0]["vs"][0]["t"] = "11:55"
    # Same reception time: same keys, another arrival.
    other = raw_doc(changed)

    result = sink.save(other, predictions.explode_answer(other).predictions)

    assert len(result.predictions.conflicts) == 1
    stored = mongo_db[predictions.PREDICTIONS].find_one(
        {"vehicle_id": "64701", "stop_id": 260016780}
    )
    assert stored is not None
    assert stored["arrival_at"] == dt.datetime(
        2026, 12, 18, 14, 50, tzinfo=dt.UTC
    )


@pytest.mark.integration
def test_two_answers_of_one_minute_are_both_kept(mongo_db):
    # The unique index of the version before 2026-12-18 must go.
    mongo_db[predictions.RAW_PREDICTIONS].create_index(
        [("collection_run_id", 1), ("route_code", 1), ("hr_at", 1)],
        unique=True,
        partialFilterExpression={"hr_at": {"$type": "date"}},
    )
    sink = predictions.MongoSink(mongo_db)
    sink.prepare()
    sink.save(raw_doc(), predictions.explode_answer(raw_doc()).predictions)
    changed = fake_api.predictions_fixture_body()
    changed["ps"][0]["vs"][0]["t"] = "11:55"
    later = raw_doc(changed, received_at=RECEIVED_AT + dt.timedelta(seconds=5))

    result = sink.save(later, predictions.explode_answer(later).predictions)

    assert result.raw_inserted
    assert result.predictions.conflicts == []
    stored = mongo_db[predictions.PREDICTIONS].find(
        {"vehicle_id": "64701", "stop_id": 260016780}, sort=[("queried_at", 1)]
    )
    assert [d["arrival_at"].minute for d in stored] == [50, 55]


@pytest.mark.integration
def test_ensure_indexes_makes_the_natural_key_unique(mongo_db):
    predictions.ensure_indexes(mongo_db)
    predictions.ensure_indexes(mongo_db)

    indexes = mongo_db[predictions.PREDICTIONS].index_information()
    unique = [i for i in indexes.values() if i.get("unique")]
    assert [k for k, _ in unique[0]["key"]] == [
        "vehicle_id",
        "stop_id",
        "queried_at",
    ]


@pytest.mark.integration
def test_three_minutes_against_mongo(
    make_collector: Callable[..., loop.Collector], mongo_db
):
    make_collector(predictions.MongoSink(mongo_db)).run(dt.timedelta(minutes=3))

    raw = list(mongo_db[predictions.RAW_PREDICTIONS].find())
    assert len(raw) == 6
    assert {d["route_code"] for d in raw} == {ROUTE_CODE, OTHER_ROUTE_CODE}
    stored = list(mongo_db[predictions.PREDICTIONS].find())
    assert len(stored) == 3 * PREDICTIONS_PER_BODY
    raw_ids = {d["_id"] for d in raw}
    assert {p["lineage"]["snapshot_id"] for p in stored} <= raw_ids
    assert FAKE_TOKEN not in repr(raw) + repr(stored)


# Wiring in ``collect``.


@pytest.mark.parametrize(
    ("routes", "expected"), [("", None), ("8000-10, 875A-10", True)]
)
def test_collect_turns_predictions_on_only_with_routes(
    monkeypatch, tmp_path, routes, expected
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SPTRANS_TOKEN", FAKE_TOKEN)
    monkeypatch.setenv("PREDICTION_ROUTES", routes)
    seen: dict[str, Any] = {}

    class FakeCollector:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            seen.update(kwargs)

        def request_stop(self) -> None:
            pass

        def run(self, duration: dt.timedelta | None) -> int:
            return 0

    monkeypatch.setattr(loop, "Collector", FakeCollector)

    loop.collect(config.Settings(), collection_run_id=RUN_ID, duration=None)

    poller = seen["prediction_poller"]
    if expected is None:
        assert poller is None
    else:
        assert poller.enabled
