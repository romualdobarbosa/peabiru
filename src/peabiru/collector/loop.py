"""The collection loop: poll ``/Posicao``, store new snapshots, repeat.

Every ``POLL_INTERVAL_S`` seconds a cycle polls the API and, when the lines
and vehicles differ from the last snapshot stored (ADR 0006), stores the body
in raw and its readings in bronze (ADR 0004). A new ``hr`` alone stores
nothing. A cycle measures its own time and sleeps the rest of the
interval.

Nothing that goes wrong inside a cycle stops the loop:

- API errors (``api.OlhoVivoError``) are logged; the next cycle polls again.
- Mongo errors are logged and the snapshot stays in a pending queue, saved
  in order at the start of the next cycles, so a Mongo outage loses no
  snapshot as long as the queue holds (``MAX_PENDING`` snapshots, at least
  one hour at 15 s or 20 minutes at 5 s). Saving the same snapshot twice is
  harmless: raw and bronze dedup on their unique keys.
- Redis errors are logged and skipped: live positions (``live``) are the
  present only, so the next snapshot brings them up to date.
- Indexes are created and the last stored content hash is read from Mongo before
  the first poll. Until that works, cycles only retry it.

The loop ends when the duration runs out or a stop is requested (SIGTERM or
SIGINT through ``signal_handlers``), always after the current cycle ends.
Restarting with the same collection run id goes on where it stopped: the
last content hash comes from Mongo, not from memory. The duration starts
over, unless ``collect`` is told to ``resume``: then it counts from the
first snapshot of the run, so a crash does not stretch the collection.

Arrival predictions (``predictions.Poller``) run at the end of a cycle,
only while there is time left before the next poll, so they never delay
the positions.

Later capabilities (metrics, the day's GTFS) plug in at
``Collector.run_cycle``, which returns a ``CycleOutcome`` with what the
cycle did, and at ``collect``, which builds the pieces.
"""

import collections
from collections.abc import Callable, Iterator, Mapping, Sequence
import contextlib
import dataclasses
import datetime as dt
import logging
import re
import signal
import threading
import time
import types
from typing import Any, Protocol

import httpx
import pymongo
import pymongo.database
import pymongo.errors
import redis

from peabiru import config
from peabiru.collector import api
from peabiru.collector import explode
from peabiru.collector import gtfs
from peabiru.collector import live
from peabiru.collector import models
from peabiru.collector import predictions
from peabiru.collector import store
from peabiru.collector import telemetry

DEFAULT_DATABASE = "peabiru"
"""Database used when ``MONGO_URI`` names none."""

MAX_PENDING = 240
"""Snapshots kept while Mongo is down: an hour or more at the default 15 s."""

MONGO_TIMEOUT_MS = 5000
"""How long a Mongo call waits for a server before failing the cycle."""

_DURATION = re.compile(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?")

logger = logging.getLogger(__name__)


def parse_duration(text: str) -> dt.timedelta:
    """Parses a duration such as ``24h``, ``2h``, ``1m``, ``90s`` or ``1h30m``.

    Args:
        text: Hours, minutes and seconds, in that order, each optional.
            Case and surrounding spaces are ignored.

    Returns:
        The duration.

    Raises:
        ValueError: If the text is not a positive duration in that format.
    """
    match = _DURATION.fullmatch(text.strip().lower())
    if match is None or not any(match.groups()):
        raise ValueError(f"invalid duration {text!r}, use e.g. 24h, 1m or 90s")
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    duration = dt.timedelta(hours=hours, minutes=minutes, seconds=seconds)
    if not duration:
        raise ValueError(f"duration must be positive, got {text!r}")
    return duration


def default_run_id(now: dt.datetime | None = None) -> str:
    """The default collection run id: the São Paulo date, ``YYYY-MM-DD``.

    Args:
        now: Current time, aware. Defaults to the system clock.

    Returns:
        The local date of ``now``, e.g. ``2026-12-17``.
    """
    now = now or dt.datetime.now(dt.UTC)
    return now.astimezone(explode.SAO_PAULO).date().isoformat()


@dataclasses.dataclass(frozen=True)
class SaveResult:
    """What saving one snapshot did.

    Attributes:
        raw_inserted: False when raw already had the snapshot (a retry or a
            restart); the stored copy was not touched.
        readings: What happened to its readings in bronze.
    """

    raw_inserted: bool
    readings: store.UpsertResult


class Sink(Protocol):
    """Where snapshots go. ``MongoSink`` in the collector, fakes in tests."""

    def prepare(self) -> None:
        """Gets storage ready (indexes). Called until it succeeds."""

    def last_content_hash(self, collection_run_id: str) -> str | None:
        """Content hash of the last snapshot stored in the run, or None."""

    def save(
        self,
        body: Mapping[str, Any],
        readings: Sequence[models.Reading],
        *,
        collection_run_id: str,
        received_at: dt.datetime,
    ) -> SaveResult:
        """Stores the body in raw and the readings in bronze."""


class MongoSink:
    """Raw and bronze in MongoDB, through ``store``."""

    def __init__(self, db: pymongo.database.Database) -> None:
        """Wraps the collector database.

        Args:
            db: The database of the collector.
        """
        self._db = db

    def prepare(self) -> None:
        """Creates the indexes of raw and bronze."""
        store.ensure_indexes(self._db)

    def last_content_hash(self, collection_run_id: str) -> str | None:
        """Reads the content hash of the run's last snapshot from raw.

        Args:
            collection_run_id: Id of the collection run.

        Returns:
            The ``content_hash`` of the snapshot received last in the run,
            or None if the run has no snapshot yet or that one was stored
            before the field existed (2026-12-18).
        """
        document = self._db[store.RAW_SNAPSHOTS].find_one(
            {"collection_run_id": collection_run_id},
            projection={"content_hash": True},
            sort=[("received_at", pymongo.DESCENDING)],
        )
        return None if document is None else document.get("content_hash")

    def save(
        self,
        body: Mapping[str, Any],
        readings: Sequence[models.Reading],
        *,
        collection_run_id: str,
        received_at: dt.datetime,
    ) -> SaveResult:
        """Inserts the raw snapshot, then upserts its readings.

        Raw goes first, so every reading in bronze has its snapshot in raw.

        Args:
            body: The ``/Posicao`` body, as received.
            readings: The readings exploded from it.
            collection_run_id: Id of the collection run.
            received_at: When the body was received. Aware.

        Returns:
            What was written.

        Raises:
            pymongo.errors.PyMongoError: If Mongo fails.
        """
        raw_inserted = store.insert_raw_snapshot(
            self._db,
            body,
            collection_run_id=collection_run_id,
            received_at=received_at,
        )
        return SaveResult(
            raw_inserted=raw_inserted,
            readings=store.upsert_readings(self._db, readings),
        )


class Live(Protocol):
    """Where live positions go. ``live.LivePositions`` in the collector."""

    def update(
        self, readings: Sequence[models.Reading], *, now: dt.datetime
    ) -> live.UpdateResult:
        """Writes the latest position of each vehicle."""


@dataclasses.dataclass(frozen=True)
class CycleOutcome:
    """What one cycle did.

    Attributes:
        polled: Whether the API was called. False while storage is not
            ready.
        hr: ``hr`` of the polled body, or None if the poll failed.
        new_content: Whether the body differed from the last snapshot
            stored and went to the queue. None if the poll failed.
        stored: Snapshots saved in this cycle (new or retried).
        pending: Snapshots still waiting for Mongo after the cycle.
        readings_inserted: Readings written to bronze in this cycle.
        schema_failures: Schema failures in the polled body.
        conflicts: Reading conflicts found while saving.
        predictions_stored: ``/Previsao/Linha`` answers stored in raw.
        error: ``<exception type>: <message>`` of the last error, or None.
    """

    polled: bool = False
    hr: str | None = None
    new_content: bool | None = None
    stored: int = 0
    pending: int = 0
    readings_inserted: int = 0
    schema_failures: int = 0
    conflicts: int = 0
    predictions_stored: int = 0
    error: str | None = None


@dataclasses.dataclass
class _Pending:
    body: dict[str, Any]
    readings: list[models.Reading]
    received_at: dt.datetime


class Collector:
    """Runs the collection cycles of one collection run."""

    def __init__(  # noqa: PLR0913 (all but two are keyword-only)
        self,
        client: api.OlhoVivoClient,
        sink: Sink,
        *,
        collection_run_id: str,
        interval_s: float,
        now: Callable[[], dt.datetime] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] | None = None,
        live: Live | None = None,
        metrics: telemetry.CollectorMetrics | None = None,
        prediction_poller: predictions.Poller | None = None,
    ) -> None:
        """Builds the collector. Nothing runs until ``run`` or ``run_cycle``.

        Args:
            client: Olho Vivo API client.
            sink: Where snapshots are stored.
            collection_run_id: Id of the collection run.
            interval_s: Seconds from the start of one cycle to the next.
            now: Wall clock, aware; gives each body its reception time.
            monotonic: Clock that measures cycles and the duration.
            sleep: Waits between cycles. By default the wait ends early
                when a stop is requested.
            live: Where each new snapshot's positions go. None skips it.
            metrics: Where snapshots and cycles are recorded. None records
                nothing.
            prediction_poller: Runs the prediction rounds after each poll,
                within the time left in the cycle. None skips them.
        """
        self._client = client
        self._sink = sink
        self._run_id = collection_run_id
        self._interval_s = interval_s
        self._now = now or (lambda: dt.datetime.now(dt.UTC))
        self._monotonic = monotonic
        self._stop = threading.Event()
        self._sleep = sleep or self._stop.wait
        self._pending: collections.deque[_Pending] = collections.deque()
        self._ready = False
        self._last_content_hash: str | None = None
        self._live = live
        self._metrics = metrics or telemetry.noop_metrics()
        self._predictions = prediction_poller

    @property
    def stop_requested(self) -> bool:
        """Whether a stop was requested."""
        return self._stop.is_set()

    def request_stop(self) -> None:
        """Asks the loop to end once the current cycle is done."""
        self._stop.set()

    def run(self, duration: dt.timedelta | None = None) -> int:
        """Runs cycles until the duration ends or a stop is requested.

        Args:
            duration: How long to collect. None runs until a stop request.

        Returns:
            How many cycles ran.
        """
        started = self._monotonic()
        deadline = (
            None if duration is None else started + duration.total_seconds()
        )
        logger.info(
            "collection run %s started, interval %s s, duration %s",
            self._run_id,
            self._interval_s,
            duration or "until stopped",
        )
        cycles = 0
        while not self.stop_requested and (
            deadline is None or self._monotonic() < deadline
        ):
            cycle_start = self._monotonic()
            self.run_cycle()
            cycles += 1
            if self.stop_requested:
                break
            wake_at = cycle_start + self._interval_s
            if deadline is not None:
                wake_at = min(wake_at, deadline)
            wait_s = wake_at - self._monotonic()
            if wait_s > 0:
                self._sleep(wait_s)
        logger.info(
            "collection run %s ended after %d cycles (%s), %d snapshots"
            " still pending",
            self._run_id,
            cycles,
            "stop requested" if self.stop_requested else "duration reached",
            len(self._pending),
        )
        return cycles

    def run_cycle(self) -> CycleOutcome:
        """Runs one cycle: poll, queue new content, save what is queued.

        Never raises for API or Mongo errors; they are logged and reported
        in the outcome.

        Returns:
            What the cycle did.
        """
        cycle_start = self._monotonic()
        if not self._ready:
            try:
                self._prepare()
            except pymongo.errors.PyMongoError as error:
                logger.error(
                    "storage not ready, retrying next cycle: %s",
                    _describe(error),
                )
                return CycleOutcome(
                    pending=len(self._pending), error=_describe(error)
                )

        error: str | None = None
        hr: str | None = None
        new_content: bool | None = None
        schema_failures = 0
        try:
            body = self._client.get_positions()
        except api.OlhoVivoError as poll_error:
            error = _describe(poll_error)
            logger.error("poll failed, retrying next cycle: %s", error)
        else:
            received_at = self._now()
            if self._predictions is not None:
                self._predictions.learn(body)
            hr = body.get("hr")
            content_hash = explode.content_hash(body)
            new_content = content_hash != self._last_content_hash
            if new_content:
                schema_failures = self._enqueue(body, received_at)
                self._last_content_hash = content_hash
            else:
                logger.debug("content unchanged at hr %s, nothing to store", hr)

        stored, inserted, conflicts, save_error = self._flush()
        predictions_stored = (
            0
            if self._predictions is None
            else self._predictions.poll(
                cycle_start, cycle_start + self._interval_s
            )
        )
        outcome = CycleOutcome(
            polled=True,
            hr=hr,
            new_content=new_content,
            stored=stored,
            pending=len(self._pending),
            readings_inserted=inserted,
            schema_failures=schema_failures,
            conflicts=conflicts,
            predictions_stored=predictions_stored,
            error=save_error or error,
        )
        self._metrics.record_cycle(outcome)
        return outcome

    def _prepare(self) -> None:
        self._sink.prepare()
        self._last_content_hash = self._sink.last_content_hash(self._run_id)
        self._ready = True
        if self._last_content_hash is None:
            logger.info(
                "collection run %s has no snapshot to compare with, the first"
                " one will be stored",
                self._run_id,
            )
        else:
            logger.info(
                "resuming collection run %s after content %.12s",
                self._run_id,
                self._last_content_hash,
            )

    def _enqueue(self, body: dict[str, Any], received_at: dt.datetime) -> int:
        """Explodes the body and queues it; returns its schema failures."""
        result = explode.explode(
            body, collection_run_id=self._run_id, received_at=received_at
        )
        self._metrics.record_snapshot(result, received_at)
        if result.failures:
            reasons = collections.Counter(f.reason for f in result.failures)
            logger.warning(
                "hr %s: %d schema failures left out of bronze: %s",
                body.get("hr"),
                len(result.failures),
                dict(reasons),
            )
        if len(self._pending) >= MAX_PENDING:
            dropped = self._pending.popleft()
            logger.error(
                "pending queue full, dropping snapshot hr %s received at %s",
                dropped.body.get("hr"),
                dropped.received_at.isoformat(),
            )
        self._pending.append(_Pending(body, result.readings, received_at))
        self._update_live(result.readings, received_at)
        return len(result.failures)

    def _update_live(
        self, readings: list[models.Reading], received_at: dt.datetime
    ) -> None:
        if self._live is None:
            return
        try:
            self._live.update(readings, now=received_at)
        except redis.RedisError as error:
            logger.error(
                "live positions not updated, next snapshot retries: %s",
                _describe(error),
            )

    def _flush(self) -> tuple[int, int, int, str | None]:
        """Saves queued snapshots in order, stopping at the first failure.

        Returns:
            Snapshots saved, readings inserted, conflicts, and the error
            that stopped the flush (or None).
        """
        stored = inserted = conflicts = 0
        while self._pending:
            item = self._pending[0]
            try:
                result = self._sink.save(
                    item.body,
                    item.readings,
                    collection_run_id=self._run_id,
                    received_at=item.received_at,
                )
            except pymongo.errors.PyMongoError as error:
                logger.error(
                    "saving hr %s failed, %d snapshots pending, retrying"
                    " next cycle: %s",
                    item.body.get("hr"),
                    len(self._pending),
                    _describe(error),
                )
                return stored, inserted, conflicts, _describe(error)
            self._pending.popleft()
            stored += 1
            inserted += result.readings.inserted
            conflicts += len(result.readings.conflicts)
            for reading in result.readings.conflicts:
                logger.warning(
                    "reading conflict, first value kept: vehicle %s at %s",
                    reading.vehicle_id,
                    reading.captured_at.isoformat(),
                )
            logger.info(
                "stored hr %s: %d readings new, %d unchanged%s",
                item.body.get("hr"),
                result.readings.inserted,
                result.readings.unchanged,
                "" if result.raw_inserted else " (raw already stored)",
            )
        return stored, inserted, conflicts, None


def _describe(error: BaseException) -> str:
    return f"{type(error).__name__}: {error}"


def stop_handler(
    collector: Collector,
) -> Callable[[int, types.FrameType | None], None]:
    """Builds a signal handler that asks the collector to stop.

    Args:
        collector: The collector to stop.

    Returns:
        A handler for ``signal.signal``.
    """

    def handle(signum: int, frame: types.FrameType | None) -> None:
        logger.info(
            "%s received, stopping after the current cycle",
            signal.Signals(signum).name,
        )
        collector.request_stop()

    return handle


@contextlib.contextmanager
def signal_handlers(collector: Collector) -> Iterator[None]:
    """Stops the collector on SIGTERM and SIGINT while inside the block.

    The previous handlers come back on exit. Only works in the main thread.

    Args:
        collector: The collector to stop.

    Yields:
        Nothing.
    """
    handler = stop_handler(collector)
    previous = {
        signum: signal.signal(signum, handler)
        for signum in (signal.SIGTERM, signal.SIGINT)
    }
    try:
        yield
    finally:
        for signum, old in previous.items():
            signal.signal(signum, old)


def remaining_duration(
    db: pymongo.database.Database,
    collection_run_id: str,
    duration: dt.timedelta,
    *,
    now: dt.datetime,
) -> dt.timedelta:
    """How much of a run is left, counting from its first stored snapshot.

    Args:
        db: The database of the collector.
        collection_run_id: Id of the collection run.
        duration: How long the whole run lasts.
        now: Current time, aware.

    Returns:
        ``duration`` if the run has no snapshot yet, otherwise what is left
        of it. Zero or negative when the run is over.

    Raises:
        pymongo.errors.PyMongoError: If Mongo fails.
    """
    first = db[store.RAW_SNAPSHOTS].find_one(
        {"collection_run_id": collection_run_id},
        projection={"received_at": True},
        sort=[("received_at", pymongo.ASCENDING)],
    )
    if first is None:
        return duration
    return first["received_at"] + duration - now


def collect(
    settings: config.Settings,
    *,
    collection_run_id: str,
    duration: dt.timedelta | None,
    resume: bool = False,
) -> int:
    """Runs a collection with real API and Mongo, until done or stopped.

    Metrics go over OTLP when ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set. The
    GTFS zip of the day is checked first; a missing one is only a warning.

    Args:
        settings: Collector settings (token, interval, Mongo, Redis and
            OTLP endpoint and prediction routes).
        collection_run_id: Id of the collection run.
        duration: How long to collect. None runs until SIGTERM or SIGINT.
        resume: Count ``duration`` from the first snapshot of the run
            instead of from now. A run already over collects nothing.

    Returns:
        How many cycles ran.

    Raises:
        pymongo.errors.PyMongoError: If ``resume`` is set and Mongo fails
            before the first cycle.
    """
    gtfs.check_day()
    mongo: pymongo.MongoClient = pymongo.MongoClient(
        settings.mongo_uri,
        tz_aware=True,
        serverSelectionTimeoutMS=MONGO_TIMEOUT_MS,
    )
    redis_client = live.connect(settings.redis_url)
    try:
        db = mongo.get_default_database(DEFAULT_DATABASE)
        if resume and duration is not None:
            duration = remaining_duration(
                db, collection_run_id, duration, now=dt.datetime.now(dt.UTC)
            )
            if duration <= dt.timedelta(0):
                logger.info(
                    "collection run %s is already complete, nothing to do;"
                    " use another run id for a new collection",
                    collection_run_id,
                )
                return 0
        positions = live.LivePositions(
            redis_client, stopped_after_s=settings.stopped_after_s
        )

        def fleet_counts() -> telemetry.FleetCounts:
            counts = positions.counts(now=dt.datetime.now(dt.UTC))
            return telemetry.FleetCounts(counts.active, counts.stopped)

        with telemetry.meter_provider(
            settings.otel_exporter_otlp_endpoint,
            collection_run_id=collection_run_id,
        ) as provider:
            metrics = telemetry.CollectorMetrics(
                provider.get_meter(telemetry.METER_NAME),
                fleet_counts=fleet_counts,
            )
            transport = telemetry.InstrumentedTransport(
                httpx.HTTPTransport(), metrics
            )
            with api.OlhoVivoClient.from_settings(
                settings, transport=transport
            ) as client:
                poller = predictions.Poller(
                    client,
                    predictions.MongoSink(db),
                    routes=settings.prediction_routes,
                    collection_run_id=collection_run_id,
                    now=lambda: dt.datetime.now(dt.UTC),
                    monotonic=time.monotonic,
                    reserve_s=min(
                        api.REQUEST_TIMEOUT_S, settings.poll_interval_s / 2
                    ),
                )
                collector = Collector(
                    client,
                    MongoSink(db),
                    collection_run_id=collection_run_id,
                    interval_s=settings.poll_interval_s,
                    live=positions,
                    metrics=metrics,
                    prediction_poller=poller if poller.enabled else None,
                )
                with signal_handlers(collector):
                    return collector.run(duration)
    finally:
        redis_client.close()
        mongo.close()
