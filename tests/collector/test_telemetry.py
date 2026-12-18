"""Tests for the collector metrics, read back with an in-memory reader."""

from collections.abc import Iterator
import datetime as dt
from typing import Any

import httpx
from opentelemetry.sdk import metrics as sdk_metrics
from opentelemetry.sdk.metrics import export as metrics_export
import pydantic
import pytest

from collector import fake_api
from collector import test_loop
from peabiru.collector import api
from peabiru.collector import explode
from peabiru.collector import loop
from peabiru.collector import models
from peabiru.collector import store
from peabiru.collector import telemetry

FAKE_TOKEN = "fake-token-0123456789abcdef"
RECEIVED_AT = dt.datetime(2026, 12, 17, 17, 33, 0, tzinfo=dt.UTC)


@pytest.fixture
def provider_and_reader() -> Iterator[
    tuple[sdk_metrics.MeterProvider, metrics_export.InMemoryMetricReader]
]:
    reader = metrics_export.InMemoryMetricReader()
    provider = sdk_metrics.MeterProvider(metric_readers=[reader])
    yield provider, reader
    provider.shutdown()


@pytest.fixture
def reader(provider_and_reader) -> metrics_export.InMemoryMetricReader:
    return provider_and_reader[1]


@pytest.fixture
def meter(provider_and_reader):
    return provider_and_reader[0].get_meter("test")


@pytest.fixture
def metrics(meter) -> telemetry.CollectorMetrics:
    return telemetry.CollectorMetrics(meter)


def _points(
    reader: metrics_export.InMemoryMetricReader,
) -> dict[str, list[Any]]:
    """Data points of every metric collected so far, by metric name."""
    data = reader.get_metrics_data()
    points: dict[str, list[Any]] = {}
    if data is None:
        return points
    for resource_metrics in data.resource_metrics:
        for scope_metrics in resource_metrics.scope_metrics:
            for metric in scope_metrics.metrics:
                points.setdefault(metric.name, []).extend(
                    metric.data.data_points
                )
    return points


def _by_attrs(points: list[Any]) -> dict[tuple, Any]:
    return {tuple(sorted(p.attributes.items())): p for p in points}


def _reading(vehicle_id: str, captured_at: dt.datetime) -> models.Reading:
    base = explode.explode(
        fake_api.fixture_body(),
        collection_run_id="2026-12-17",
        received_at=RECEIVED_AT,
    ).readings[0]
    return base.model_copy(
        update={"vehicle_id": vehicle_id, "captured_at": captured_at}
    )


def _result(
    lags_s: list[float], failure_reasons: tuple[str, ...] | list[str] = ()
) -> explode.ExplodeResult:
    readings = [
        _reading(f"v{i}", RECEIVED_AT - dt.timedelta(seconds=lag))
        for i, lag in enumerate(lags_s)
    ]
    failures = [
        explode.SchemaFailure(scope="vehicle", reason=reason, detail="bad")
        for reason in failure_reasons
    ]
    return explode.ExplodeResult(readings=readings, failures=failures)


# Pure calculations.


def test_capture_lag_is_reception_minus_ta():
    reading = _reading("v1", RECEIVED_AT - dt.timedelta(seconds=42))
    assert telemetry.capture_lag_seconds(reading, RECEIVED_AT) == 42.0


def test_api_endpoint_drops_base_path_and_query():
    url = httpx.URL(f"{api.BASE_URL}/Login/Autenticar?token={FAKE_TOKEN}")
    assert telemetry.api_endpoint(url) == "/Login/Autenticar"


# Snapshots and cycles.


def test_snapshot_records_capture_lag_of_every_reading(metrics, reader):
    metrics.record_snapshot(_result([10, 20, 60]), RECEIVED_AT)

    (point,) = _points(reader)["reading_capture_lag_seconds"]
    assert point.count == 3
    assert point.sum == pytest.approx(90.0)


def test_snapshot_sets_vehicles_counting_schema_failures(metrics, reader):
    metrics.record_snapshot(
        _result([10, 20], ["vehicle.ta:datetime_parsing"]), RECEIVED_AT
    )

    (point,) = _points(reader)["snapshot_vehicles"]
    assert point.value == 3


def test_snapshot_level_failure_is_not_a_vehicle(metrics, reader):
    result = explode.ExplodeResult(
        readings=[],
        failures=[
            explode.SchemaFailure(
                scope="snapshot", reason="snapshot.hr:missing", detail="x"
            )
        ],
    )
    metrics.record_snapshot(result, RECEIVED_AT)

    (point,) = _points(reader)["snapshot_vehicles"]
    assert point.value == 0


def test_schema_errors_are_counted_by_reason(metrics, reader):
    metrics.record_snapshot(
        _result(
            [5],
            [
                "vehicle.ta:datetime_parsing",
                "vehicle.ta:datetime_parsing",
                "vehicle.px:float_parsing",
            ],
        ),
        RECEIVED_AT,
    )

    points = _by_attrs(_points(reader)["schema_errors_total"])
    assert points[(("reason", "vehicle.ta:datetime_parsing"),)].value == 2
    assert points[(("reason", "vehicle.px:float_parsing"),)].value == 1


def test_cadence_is_time_between_content_changes(metrics, reader):
    metrics.record_snapshot(_result([5]), RECEIVED_AT)
    assert "snapshot_refresh_seconds" not in _points(reader)

    metrics.record_snapshot(
        _result([5]), RECEIVED_AT + dt.timedelta(seconds=45)
    )
    metrics.record_snapshot(
        _result([5]), RECEIVED_AT + dt.timedelta(seconds=105)
    )

    (point,) = _points(reader)["snapshot_refresh_seconds"]
    assert point.count == 2
    assert point.sum == pytest.approx(105.0)
    assert point.min == pytest.approx(45.0)
    assert point.max == pytest.approx(60.0)


def test_cycle_counts_unchanged_polls_and_conflicts(metrics, reader):
    metrics.record_cycle(
        loop.CycleOutcome(polled=True, hr="14:33", new_content=False)
    )
    # A new hr over the same content is unchanged; so is a body without hr.
    metrics.record_cycle(loop.CycleOutcome(polled=True, new_content=False))
    metrics.record_cycle(
        loop.CycleOutcome(
            polled=True, hr="14:33", new_content=True, conflicts=2
        )
    )
    # A failed poll is neither unchanged nor new.
    metrics.record_cycle(loop.CycleOutcome(polled=True, error="x"))
    metrics.record_cycle(loop.CycleOutcome(error="storage not ready"))

    points = _points(reader)
    assert points["snapshot_unchanged_total"][0].value == 2
    assert points["reading_conflicts_total"][0].value == 2


# API calls, through the instrumented transport.


def _client(handler, metrics) -> httpx.Client:
    transport = telemetry.InstrumentedTransport(
        httpx.MockTransport(handler), metrics
    )
    return httpx.Client(base_url=api.BASE_URL, transport=transport)


def test_api_calls_are_counted_and_timed_by_endpoint_and_status(
    metrics, reader
):
    statuses = iter([200, 500, 200])

    def handler(request):
        return httpx.Response(next(statuses), json={"hr": "14:33", "l": []})

    with _client(handler, metrics) as client:
        for _ in range(3):
            client.get("/Posicao")

    points = _points(reader)
    totals = _by_attrs(points["api_requests_total"])
    assert totals[(("endpoint", "/Posicao"), ("status", "200"))].value == 2
    assert totals[(("endpoint", "/Posicao"), ("status", "500"))].value == 1
    durations = _by_attrs(points["api_request_duration_seconds"])
    assert durations[(("endpoint", "/Posicao"), ("status", "200"))].count == 2


def test_api_timeout_is_counted_and_raised(metrics, reader):
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    with _client(handler, metrics) as client, pytest.raises(httpx.ReadTimeout):
        client.get("/Posicao")

    totals = _by_attrs(_points(reader)["api_requests_total"])
    assert totals[(("endpoint", "/Posicao"), ("status", "timeout"))].value == 1


def test_network_error_is_counted(metrics, reader):
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    with _client(handler, metrics) as client, pytest.raises(httpx.ConnectError):
        client.get("/Posicao")

    totals = _by_attrs(_points(reader)["api_requests_total"])
    assert totals[(("endpoint", "/Posicao"), ("status", "network_error"))]


@pytest.mark.parametrize(
    ("response", "result"),
    [
        (httpx.Response(200, json=True), "success"),
        (httpx.Response(200, json=False), "refused"),
        (httpx.Response(401), "unauthorized"),
        (httpx.Response(503), "error"),
        (httpx.Response(200, content=b"<html>"), "refused"),
    ],
)
def test_login_is_counted_by_result(metrics, reader, response, result):
    with _client(lambda request: response, metrics) as client:
        answer = client.post("/Login/Autenticar", params={"token": FAKE_TOKEN})
        answer.read()

    (point,) = _points(reader)["api_login_total"]
    assert dict(point.attributes) == {"result": result}
    assert point.value == 1


def test_login_body_still_reaches_the_client(metrics):
    with _client(lambda request: httpx.Response(200, json=True), metrics) as c:
        assert c.post("/Login/Autenticar").json() is True


def test_login_timeout_counts_as_error(metrics, reader):
    def handler(request):
        raise httpx.ConnectTimeout("slow", request=request)

    with (
        _client(handler, metrics) as client,
        pytest.raises(httpx.TimeoutException),
    ):
        client.post("/Login/Autenticar")

    (point,) = _points(reader)["api_login_total"]
    assert dict(point.attributes) == {"result": "error"}


# Live fleet gauges (values come from Redis, injected).


def test_fleet_gauges_read_the_injected_source(meter, reader):
    telemetry.CollectorMetrics(
        meter,
        fleet_counts=lambda: telemetry.FleetCounts(active=120, stopped=7),
    )

    points = _points(reader)
    assert points["vehicles_active"][0].value == 120
    assert points["vehicles_stopped"][0].value == 7


def test_fleet_gauges_skip_a_failing_source(meter, reader, caplog):
    def broken() -> telemetry.FleetCounts:
        raise ConnectionError("redis down")

    telemetry.CollectorMetrics(meter, fleet_counts=broken)

    points = _points(reader)
    assert "vehicles_active" not in points
    assert "vehicles_stopped" not in points
    assert "redis down" in caplog.text


def test_fleet_gauges_without_source_report_nothing(metrics, reader):
    points = _points(reader)
    assert "vehicles_active" not in points


# Wiring: provider from settings, and the loop end to end.


def test_no_endpoint_means_metrics_off():
    with telemetry.meter_provider(None, collection_run_id="r") as provider:
        meter = provider.get_meter("x")
        telemetry.CollectorMetrics(meter).record_cycle(
            loop.CycleOutcome(polled=True, hr="14:33")
        )
    assert not isinstance(provider, sdk_metrics.MeterProvider)


def test_endpoint_builds_an_otlp_provider_named_after_the_run():
    with telemetry.meter_provider(
        "http://127.0.0.1:1", collection_run_id="2026-12-17"
    ) as provider:
        assert isinstance(provider, sdk_metrics.MeterProvider)
        attributes = provider._sdk_config.resource.attributes
        assert attributes["service.name"] == "peabiru-collector"
        assert attributes["peabiru.collection_run_id"] == "2026-12-17"


def test_metrics_url_appends_the_otlp_metrics_path():
    assert (
        telemetry.metrics_url("http://localhost:4318/")
        == "http://localhost:4318/v1/metrics"
    )


class ConflictingSink(test_loop.MemorySink):
    """Memory sink that reports one conflict per saved snapshot."""

    def save(self, body, readings, **kwargs):
        result = super().save(body, readings, **kwargs)
        return loop.SaveResult(
            raw_inserted=result.raw_inserted,
            readings=store.UpsertResult(
                inserted=result.readings.inserted,
                unchanged=result.readings.unchanged,
                conflicts=list(readings[:1]),
            ),
        )


def test_cadence_ignores_a_new_hr_over_the_same_content(metrics, reader):
    clock = fake_api.FakeClock(test_loop.START)
    bodies = []
    # Content changes at the third poll, hr at the second.
    for hr, vehicle in (("14:32", 1), ("14:33", 1), ("14:33", 2)):
        body = fake_api.fixture_body() | {"hr": hr}
        body["l"][0]["vs"][0]["p"] = vehicle
        bodies.append(body)
    with api.OlhoVivoClient(
        pydantic.SecretStr(FAKE_TOKEN),
        transport=httpx.MockTransport(fake_api.FakeApi(iter(bodies).__next__)),
        sleep=clock.sleep,
    ) as client:
        loop.Collector(
            client,
            test_loop.MemorySink(),
            collection_run_id=test_loop.RUN_ID,
            interval_s=5,
            now=clock.now,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
            metrics=metrics,
        ).run(dt.timedelta(seconds=15))

    points = _points(reader)
    (refresh,) = points["snapshot_refresh_seconds"]
    assert refresh.count == 1
    assert refresh.sum == pytest.approx(10.0)
    assert points["snapshot_unchanged_total"][0].value == 1


def test_short_run_emits_every_metric_without_the_token(meter, reader):
    clock = fake_api.FakeClock(test_loop.START)
    olho_vivo = fake_api.FakeApi(fake_api.AdvancingPositions(clock))
    olho_vivo.on_request = lambda request: clock.advance(test_loop.REQUEST_S)
    # Expired session once: a second login must show up in the metrics.
    olho_vivo.positions_script.append(
        lambda request: httpx.Response(401, json={"Message": "denied"})
    )
    metrics = telemetry.CollectorMetrics(
        meter,
        fleet_counts=lambda: telemetry.FleetCounts(active=4, stopped=1),
    )
    olho_vivo.positions_body = _with_bad_first_vehicle(
        fake_api.AdvancingPositions(clock)
    )
    client = api.OlhoVivoClient(
        pydantic.SecretStr(FAKE_TOKEN),
        transport=telemetry.InstrumentedTransport(
            httpx.MockTransport(olho_vivo), metrics
        ),
        sleep=clock.sleep,
    )
    with client:
        collector = loop.Collector(
            client,
            ConflictingSink(),
            collection_run_id=test_loop.RUN_ID,
            interval_s=test_loop.INTERVAL_S,
            now=clock.now,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
            metrics=metrics,
        )
        collector.run(dt.timedelta(minutes=2))

    points = _points(reader)
    assert set(points) == set(telemetry.METRIC_NAMES)
    logins = _by_attrs(points["api_login_total"])
    assert logins[(("result", "success"),)].value == 2
    assert str(reader.get_metrics_data()).count(FAKE_TOKEN) == 0


def _with_bad_first_vehicle(positions):
    def build():
        body = positions()
        body["l"][0]["vs"][0]["ta"] = "not a time"
        return body

    return build
