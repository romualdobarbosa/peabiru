"""Collector metrics, sent over OTLP to the OpenTelemetry Collector.

``CollectorMetrics`` owns every instrument in the metrics table of
``docs/spec/SPEC-coletor.md``. Three places feed it:

- ``InstrumentedTransport`` wraps the httpx transport of the API client and
  times every request (``api_*``), so ``api.py`` knows nothing of metrics.
- ``loop.Collector`` calls ``record_snapshot`` for each new content and
  ``record_cycle`` at the end of each cycle.
- ``vehicles_active`` and ``vehicles_stopped`` are observable gauges read at
  export time from an injected ``fleet_counts`` function (Redis, C6).

``meter_provider`` builds the OTLP pipeline from ``OTEL_EXPORTER_OTLP_ENDPOINT``
(``config.Settings``). Without an endpoint the metrics go to a no-op
provider and the collector runs as usual.

Labels are low cardinality on purpose: API path without the query string
(the token travels in the login query), HTTP status, login result and schema
failure reason. The collection run id goes in the resource, once.
"""

from collections.abc import Callable, Iterable, Iterator
import contextlib
import datetime as dt
import logging
import time
from typing import TYPE_CHECKING, NamedTuple

import httpx
from opentelemetry.exporter.otlp.proto.http import metric_exporter
import opentelemetry.metrics
from opentelemetry.sdk import metrics as sdk_metrics
from opentelemetry.sdk import resources
from opentelemetry.sdk.metrics import export as metrics_export

from peabiru.collector import api
from peabiru.collector import explode
from peabiru.collector import models

if TYPE_CHECKING:
    from peabiru.collector import loop

SERVICE_NAME = "peabiru-collector"
"""``service.name`` of the collector in the OTLP resource."""

METER_NAME = "peabiru.collector"

METRIC_NAMES = (
    "api_request_duration_seconds",
    "api_requests_total",
    "api_login_total",
    "snapshot_refresh_seconds",
    "snapshot_unchanged_total",
    "reading_capture_lag_seconds",
    "snapshot_vehicles",
    "schema_errors_total",
    "reading_conflicts_total",
    "vehicles_active",
    "vehicles_stopped",
)
"""Every metric the collector emits, as in the spec table."""

# Histogram buckets, in seconds. The SDK default (0, 5, 10, 25, ... 10000)
# fits milliseconds, not these.
API_DURATION_BUCKETS_S = (0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)
"""A request times out at ``api.REQUEST_TIMEOUT_S`` (10 s)."""

REFRESH_BUCKETS_S = (5, 10, 15, 20, 30, 45, 60, 75, 90, 120, 180, 300, 600)
"""Positions were seen changing within 21 s; polls run every 5 to 15 s."""

CAPTURE_LAG_BUCKETS_S = (5, 15, 30, 60, 90, 120, 180, 300, 600, 1800, 3600)
"""Most readings should be a minute or two old; stale ones go up to hours."""

logger = logging.getLogger(__name__)


class FleetCounts(NamedTuple):
    """Live fleet counts, read from Redis.

    Attributes:
        active: Vehicles with a live position.
        stopped: Of those, vehicles that have not moved for more than
            ``STOPPED_AFTER_S``.
    """

    active: int
    stopped: int


FleetSource = Callable[[], FleetCounts]
"""Returns the current fleet counts; may raise if Redis is down."""


def capture_lag_seconds(
    reading: models.Reading, received_at: dt.datetime
) -> float:
    """Returns how long SPTrans took to deliver a reading (capture lag).

    Args:
        reading: The reading as reported by the API.
        received_at: When Peabiru received the snapshot. Aware.

    Returns:
        Seconds between ``ta`` and reception.
    """
    return (received_at - reading.captured_at).total_seconds()


def api_endpoint(url: httpx.URL) -> str:
    """The metric label of an API call: its path, without base or query.

    Args:
        url: Full request URL.

    Returns:
        The path relative to ``api.BASE_URL``, e.g. ``/Posicao``. The query
        string, which holds the token at login, is never part of it.
    """
    base_path = httpx.URL(api.BASE_URL).path.rstrip("/")
    path = url.path
    if path.startswith(base_path):
        path = path[len(base_path) :]
    return path or "/"


class CollectorMetrics:
    """The collector's instruments, and how each event updates them."""

    def __init__(
        self,
        meter: opentelemetry.metrics.Meter,
        *,
        fleet_counts: FleetSource | None = None,
    ) -> None:
        """Creates the instruments on a meter.

        Args:
            meter: Where the instruments live.
            fleet_counts: Source of ``vehicles_active`` and
                ``vehicles_stopped``, read at each export. None leaves both
                gauges without data until a source exists.
        """
        self._fleet_counts = fleet_counts
        self._last_change_at: dt.datetime | None = None
        self._api_duration = meter.create_histogram(
            "api_request_duration_seconds",
            unit="s",
            description="Olho Vivo API latency, by endpoint and status.",
            explicit_bucket_boundaries_advisory=API_DURATION_BUCKETS_S,
        )
        self._api_requests = meter.create_counter(
            "api_requests_total",
            description="Olho Vivo API requests, by endpoint and status.",
        )
        self._logins = meter.create_counter(
            "api_login_total",
            description="Olho Vivo API logins, by result.",
        )
        self._refresh = meter.create_histogram(
            "snapshot_refresh_seconds",
            unit="s",
            description="Cadence: time between changes of content.",
            explicit_bucket_boundaries_advisory=REFRESH_BUCKETS_S,
        )
        self._unchanged = meter.create_counter(
            "snapshot_unchanged_total",
            description="Polls that brought the same content as the last one.",
        )
        self._capture_lag = meter.create_histogram(
            "reading_capture_lag_seconds",
            unit="s",
            description="Capture lag: time between ta and reception.",
            explicit_bucket_boundaries_advisory=CAPTURE_LAG_BUCKETS_S,
        )
        self._vehicles = meter.create_gauge(
            "snapshot_vehicles",
            description="Vehicles in the last new snapshot.",
        )
        self._schema_errors = meter.create_counter(
            "schema_errors_total",
            description="Schema failures left out of bronze, by reason.",
        )
        self._conflicts = meter.create_counter(
            "reading_conflicts_total",
            description="Same reading key with different content.",
        )
        meter.create_observable_gauge(
            "vehicles_active",
            callbacks=[self._observe_active],
            description="Vehicles with a live position in Redis.",
        )
        meter.create_observable_gauge(
            "vehicles_stopped",
            callbacks=[self._observe_stopped],
            description="Live vehicles stopped longer than STOPPED_AFTER_S.",
        )

    def record_api_call(
        self, endpoint: str, status: str, duration_s: float
    ) -> None:
        """Records one HTTP request to the API.

        Args:
            endpoint: Path, as given by ``api_endpoint``.
            status: HTTP status code, ``timeout`` or ``network_error``.
            duration_s: Time from sending the request to the response
                headers, or to the failure.
        """
        attributes = {"endpoint": endpoint, "status": status}
        self._api_requests.add(1, attributes)
        self._api_duration.record(duration_s, attributes)

    def record_login(self, result: str) -> None:
        """Records one login attempt.

        Args:
            result: ``success``, ``refused`` (answered anything but
                ``true``), ``unauthorized`` (401) or ``error``.
        """
        self._logins.add(1, {"result": result})

    def record_snapshot(
        self, result: explode.ExplodeResult, received_at: dt.datetime
    ) -> None:
        """Records a snapshot with new content.

        The cadence is the time between the receptions of two changes of
        content (lines and vehicles, not ``hr``) seen by this process, so
        the first snapshot after a start records none. Its precision is the
        polling interval.

        Args:
            result: Readings and schema failures of the snapshot.
            received_at: When the snapshot was received. Aware.
        """
        if self._last_change_at is not None:
            self._refresh.record(
                (received_at - self._last_change_at).total_seconds()
            )
        self._last_change_at = received_at
        for reading in result.readings:
            self._capture_lag.record(capture_lag_seconds(reading, received_at))
        for failure in result.failures:
            self._schema_errors.add(1, {"reason": failure.reason})
        # A line failure is reported once per vehicle; a snapshot failure
        # is about no vehicle in particular.
        vehicle_failures = sum(f.scope != "snapshot" for f in result.failures)
        self._vehicles.set(len(result.readings) + vehicle_failures)

    def record_cycle(self, outcome: "loop.CycleOutcome") -> None:
        """Records what a cycle did: unchanged polls and reading conflicts.

        Args:
            outcome: The cycle's outcome.
        """
        if outcome.new_content is False:
            self._unchanged.add(1)
        if outcome.conflicts:
            self._conflicts.add(outcome.conflicts)

    def _read_fleet(self) -> FleetCounts | None:
        if self._fleet_counts is None:
            return None
        try:
            return self._fleet_counts()
        except Exception as error:  # the export must go on
            logger.warning(
                "fleet counts unavailable: %s: %s", type(error).__name__, error
            )
            return None

    def _observe_active(
        self, options: opentelemetry.metrics.CallbackOptions
    ) -> Iterable[opentelemetry.metrics.Observation]:
        counts = self._read_fleet()
        if counts is not None:
            yield opentelemetry.metrics.Observation(counts.active)

    def _observe_stopped(
        self, options: opentelemetry.metrics.CallbackOptions
    ) -> Iterable[opentelemetry.metrics.Observation]:
        counts = self._read_fleet()
        if counts is not None:
            yield opentelemetry.metrics.Observation(counts.stopped)


class InstrumentedTransport(httpx.BaseTransport):
    """httpx transport that records every API request in the metrics.

    Wraps the real transport. Login responses are read here to tell
    ``true`` from ``false``; they are a few bytes, and httpx keeps the read
    body for the client.
    """

    def __init__(
        self,
        transport: httpx.BaseTransport,
        metrics: CollectorMetrics,
        *,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        """Wraps a transport.

        Args:
            transport: The transport that really sends the requests.
            metrics: Where requests are recorded.
            monotonic: Clock for the durations.
        """
        self._transport = transport
        self._metrics = metrics
        self._monotonic = monotonic

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        """Sends the request through the wrapped transport and records it.

        Args:
            request: The request.

        Returns:
            The response of the wrapped transport.

        Raises:
            httpx.TransportError: Whatever the wrapped transport raises,
                after it is recorded.
        """
        endpoint = api_endpoint(request.url)
        is_login = endpoint == api.LOGIN_PATH
        started = self._monotonic()
        try:
            response = self._transport.handle_request(request)
        except httpx.TimeoutException:
            self._record(endpoint, "timeout", started, is_login, "error")
            raise
        except httpx.TransportError:
            self._record(endpoint, "network_error", started, is_login, "error")
            raise
        login_result = _login_result(response) if is_login else None
        self._record(
            endpoint,
            str(response.status_code),
            started,
            is_login,
            login_result,
        )
        return response

    def close(self) -> None:
        """Closes the wrapped transport."""
        self._transport.close()

    def _record(
        self,
        endpoint: str,
        status: str,
        started: float,
        is_login: bool,
        login_result: str | None,
    ) -> None:
        self._metrics.record_api_call(
            endpoint, status, self._monotonic() - started
        )
        if is_login and login_result is not None:
            self._metrics.record_login(login_result)


def _login_result(response: httpx.Response) -> str:
    if response.status_code == httpx.codes.UNAUTHORIZED:
        return "unauthorized"
    if not response.is_success:
        return "error"
    response.read()
    return "success" if response.content.strip() == b"true" else "refused"


def metrics_url(endpoint: str) -> str:
    """The OTLP/HTTP metrics URL for a base endpoint.

    Same rule as ``OTEL_EXPORTER_OTLP_ENDPOINT`` in the OTel spec: the
    signal path is appended to the base.

    Args:
        endpoint: Base endpoint, e.g. ``http://localhost:4318``.

    Returns:
        ``<endpoint>/v1/metrics``.
    """
    return endpoint.rstrip("/") + "/v1/metrics"


@contextlib.contextmanager
def meter_provider(
    endpoint: str | None, *, collection_run_id: str
) -> Iterator[opentelemetry.metrics.MeterProvider]:
    """Builds the meter provider of a collection run, shut down on exit.

    Args:
        endpoint: Base OTLP/HTTP endpoint (``OTEL_EXPORTER_OTLP_ENDPOINT``).
            None or empty turns metrics off.
        collection_run_id: Goes in the resource of every metric.

    Yields:
        An SDK provider exporting every ``OTEL_METRIC_EXPORT_INTERVAL`` ms
        (default 60000), or a no-op provider without an endpoint. Shutting
        down exports what is left.
    """
    if not endpoint:
        logger.info("OTEL_EXPORTER_OTLP_ENDPOINT not set, metrics off")
        yield opentelemetry.metrics.NoOpMeterProvider()
        return
    exporter = metric_exporter.OTLPMetricExporter(
        endpoint=metrics_url(endpoint)
    )
    provider = sdk_metrics.MeterProvider(
        metric_readers=[metrics_export.PeriodicExportingMetricReader(exporter)],
        resource=resources.Resource.create(
            {
                resources.SERVICE_NAME: SERVICE_NAME,
                "peabiru.collection_run_id": collection_run_id,
            }
        ),
    )
    logger.info("exporting metrics to %s", metrics_url(endpoint))
    try:
        yield provider
    finally:
        provider.shutdown()


def noop_metrics() -> CollectorMetrics:
    """Metrics that go nowhere, for a collector built without them."""
    return CollectorMetrics(
        opentelemetry.metrics.NoOpMeterProvider().get_meter(METER_NAME)
    )
