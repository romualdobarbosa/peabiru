"""Arrival predictions of a fixed sample of routes (ADR 0007).

Every ``PREDICTION_INTERVAL_S`` seconds, a round calls ``/Previsao/Linha``
once for each direction of each route in ``PREDICTION_ROUTES``. Each answer
goes to raw (``raw_predictions``) and its predictions to bronze
(``predictions``), as ``/Posicao`` does with ``raw_snapshots`` and
``readings`` (ADR 0004).

From route sign to ``cl``. The config lists route signs (``8000-10``); the
endpoint wants the internal code ``cl`` of one route direction, and a route
has two. The poller learns them from every ``/Posicao`` body the loop
already fetches, whose lines carry ``c``, ``cl`` and ``sl``. No extra call,
the code is the same one bronze readings store, and a direction shows up as
soon as a vehicle runs on it. A direction with no vehicle on the road is
not queried, and it would have no predictions anyway.

Keys and ids, deterministic as in ``store``:

- raw: ``<run id>:<cl>:<received_at, UTC, milliseconds>Z``. Every answer
  is stored: ``hr`` only names a minute, so two answers with the same ``hr``
  can differ (ADR 0006). A malformed body is stored too.
- bronze: one prediction per (vehicle, stop, query moment), id
  ``<vehicle_id>@<stop_id>@<queried_at>Z``. The query moment
  (``queried_at``) is when the answer was received. Same key with other
  content is a conflict: the first value stays.

The arrival ``t`` is ``HH:MM`` local time, like ``hr``. It gets its date from
``explode.resolve_hr`` against ``queried_at``, so an arrival at ``00:10``
predicted at ``23:55`` lands on the next day.

Predictions never hold the positions back. A call is tried once
(``SINGLE_TRY``): a failure is logged and the next round asks again. Calls
only start while there is ``reserve_s`` left before the next ``/Posicao``
poll; the rest of the round waits for the next cycle. API and Mongo errors
are logged and skipped, with no pending queue: a lost answer is one minute
of one direction.
"""

import collections
from collections.abc import Callable, Iterable, Mapping, Sequence
import copy
import dataclasses
import datetime as dt
import logging
from typing import Annotated, Any, Literal, Protocol

import pydantic
import pymongo
import pymongo.database
import pymongo.errors

from peabiru.collector import api
from peabiru.collector import explode
from peabiru.collector import models
from peabiru.collector import store

RAW_PREDICTIONS = "raw_predictions"
PREDICTIONS = "predictions"

PREDICTION_INTERVAL_S = 60.0
"""Seconds from the start of one round to the next (ADR 0007)."""

SINGLE_TRY = api.RetryPolicy(max_attempts=1)
"""Retry policy of a prediction call: no retry, no wait."""

CALL_TIMEOUT_S = 4.0
"""Timeout of a prediction call, and time kept free before the next
``/Posicao``. Must stay well below the poll interval (10 s by default), or no
prediction call ever finds room to start."""

ROUND_SLACK_S = 1.0
"""A round starts with a cycle that begins up to this early. Without it, a
cycle starting a hair before the 60 s mark would push the round a whole
poll interval later."""

Scope = Literal["response", "stop", "vehicle"]

logger = logging.getLogger(__name__)

_RAW_CONFIG = pydantic.ConfigDict(extra="allow")
_BRONZE_CONFIG = pydantic.ConfigDict(extra="forbid", frozen=True)
_HH_MM = r"^([01]\d|2[0-3]):[0-5]\d$"


class Response(pydantic.BaseModel):
    """The whole ``/Previsao/Linha`` response.

    Attributes:
        hr: Reference time of the answer, ``HH:MM`` in São Paulo time.
        ps: Stops, validated one by one later.
    """

    model_config = _RAW_CONFIG

    hr: Annotated[str, pydantic.Field(pattern=_HH_MM)]
    ps: list[Any]


class Stop(pydantic.BaseModel):
    """One stop of the response (item of ``ps``).

    Attributes:
        cp: SPTrans code of the stop.
        np: Stop name. Often empty, and sometimes null, which is read as
            empty (the name can come from the GTFS, by ``cp``).
        py: Latitude.
        px: Longitude.
        vs: Vehicles on their way to the stop, validated one by one later.
    """

    model_config = _RAW_CONFIG

    cp: int
    np: str
    py: models.Latitude
    px: models.Longitude
    vs: list[Any]

    @pydantic.field_validator("np", mode="before")
    @classmethod
    def _null_name_is_empty(cls, value: Any) -> Any:
        return "" if value is None else value


class PredictedVehicle(pydantic.BaseModel):
    """One vehicle on its way to a stop (item of ``vs``).

    Attributes:
        p: Vehicle prefix. Numbers become strings.
        t: Predicted arrival, ``HH:MM`` in São Paulo time.
        a: Whether the vehicle is accessible.
        ta: When SPTrans captured the vehicle's position. Aware.
        py: Latitude of that position.
        px: Longitude of that position.
    """

    model_config = pydantic.ConfigDict(
        extra="allow", coerce_numbers_to_str=True
    )

    p: Annotated[str, pydantic.Field(min_length=1)]
    t: Annotated[str, pydantic.Field(pattern=_HH_MM)]
    a: bool
    ta: pydantic.AwareDatetime
    py: models.Latitude
    px: models.Longitude


class Prediction(pydantic.BaseModel):
    """One prediction (glossary: previsão), as stored in bronze.

    The natural key is (``vehicle_id``, ``stop_id``, ``queried_at``).

    Attributes:
        vehicle_id: Vehicle prefix (``p``).
        stop_id: SPTrans code of the stop (``cp``).
        queried_at: When Peabiru received the answer, in UTC.
        route: Full route sign, ``lt-tl``.
        route_code: Internal code of the route direction (``cl``) queried.
        direction: API direction ``sl`` of that ``cl``, 1 or 2.
        stop_name: Stop name (``np``), empty when the API gives none.
        stop_location: Stop position as a GeoJSON point.
        arrival_at: Predicted arrival (``t``) with its date, in UTC.
        accessible: Whether the vehicle is accessible (``a``).
        captured_at: When SPTrans captured the vehicle's position (``ta``),
            in UTC.
        location: Vehicle position as a GeoJSON point.
        lineage: Where the prediction came from; ``snapshot_id`` and
            ``snapshot_hr`` are the raw answer's ``_id`` and ``hr``.
    """

    model_config = _BRONZE_CONFIG

    vehicle_id: str
    stop_id: int
    queried_at: pydantic.AwareDatetime
    route: str
    route_code: int
    direction: Literal[1, 2]
    stop_name: str
    stop_location: models.Point
    arrival_at: pydantic.AwareDatetime
    accessible: bool
    captured_at: pydantic.AwareDatetime
    location: models.Point
    lineage: models.Lineage


@dataclasses.dataclass(frozen=True, order=True)
class RouteDirection:
    """A route direction to query.

    Attributes:
        route: Full route sign, ``lt-tl`` (``c``).
        route_code: Internal SPTrans code (``cl``).
        direction: API direction ``sl``, 1 or 2.
    """

    route: str
    route_code: int
    direction: int


@dataclasses.dataclass(frozen=True)
class PredictionFailure:
    """A part of an answer that failed validation and stays out of bronze.

    Attributes:
        scope: Which level failed. A stop failure is reported once per
            vehicle of that stop when its vehicles can be counted.
        reason: Short reason, ``<scope>.<field>:<error type>``.
        detail: Human-readable message from pydantic, for logs.
    """

    scope: Scope
    reason: str
    detail: str


@dataclasses.dataclass(frozen=True)
class ExplodeResult:
    """Predictions and failures from one answer.

    Attributes:
        predictions: One per valid vehicle of each stop, in answer order.
        failures: One per invalid vehicle (or stop, or answer).
    """

    predictions: list[Prediction]
    failures: list[PredictionFailure]


@dataclasses.dataclass(frozen=True)
class SaveResult:
    """What saving one answer did.

    Attributes:
        raw_inserted: False when raw already had the answer.
        predictions: What happened to its predictions in bronze.
    """

    raw_inserted: bool
    predictions: store.UpsertResult[Prediction]


def route_directions(
    positions_body: Mapping[str, Any], routes: Iterable[str]
) -> set[RouteDirection]:
    """Finds the ``cl`` of each direction of the routes in a ``/Posicao`` body.

    Lines of other routes are skipped before validation; a line of a wanted
    route that fails validation is skipped too.

    Args:
        positions_body: A ``/Posicao`` body, as received.
        routes: Route signs, ``lt-tl``.

    Returns:
        The route directions found. Empty if none runs right now.
    """
    wanted = set(routes)
    lines = positions_body.get("l")
    if not wanted or not isinstance(lines, list):
        return set()
    found: set[RouteDirection] = set()
    for raw_line in lines:
        if not isinstance(raw_line, dict) or raw_line.get("c") not in wanted:
            continue
        try:
            line = models.Line.model_validate(raw_line)
        except pydantic.ValidationError:
            continue
        found.add(RouteDirection(line.c, line.cl, line.sl))
    return found


def raw_document(
    body: Mapping[str, Any],
    *,
    collection_run_id: str,
    target: RouteDirection,
    received_at: dt.datetime,
) -> dict[str, Any]:
    """Builds the raw document of one ``/Previsao/Linha`` answer.

    Args:
        body: The JSON body, as received. Copied, never changed.
        collection_run_id: Id of the collection run.
        target: The route direction queried.
        received_at: When Peabiru received the body. Must be aware.

    Returns:
        A document with ``_id``, ``collection_run_id``, ``route``,
        ``route_code``, ``direction``, ``hr`` (as received), ``hr_at``
        (``hr`` with its date, in UTC, or None if ``hr`` is not ``HH:MM``),
        ``received_at`` (UTC) and ``body``.

    Raises:
        ValueError: If ``received_at`` is naive.
    """
    doc_id = explode.snapshot_id(
        f"{collection_run_id}:{target.route_code}", received_at
    )
    hr = body.get("hr")
    try:
        Response.model_validate({"hr": hr, "ps": []})
    except pydantic.ValidationError:
        hr_at = None
    else:
        hr_at = explode.resolve_hr(hr, received_at).astimezone(dt.UTC)
    return {
        "_id": doc_id,
        "collection_run_id": collection_run_id,
        "route": target.route,
        "route_code": target.route_code,
        "direction": target.direction,
        "hr": hr,
        "hr_at": hr_at,
        "received_at": received_at.astimezone(dt.UTC),
        "body": copy.deepcopy(dict(body)),
    }


def explode_answer(raw: Mapping[str, Any]) -> ExplodeResult:
    """Turns a raw answer into bronze predictions and schema failures.

    Pure: works on the raw document only, so collection and
    ``rebuild-bronze`` give the same result. A bad vehicle, or a bad stop,
    never stops the others.

    Args:
        raw: A document built by ``raw_document``, or read back from raw.

    Returns:
        The predictions, in answer order, and the failures.
    """
    received_at = raw["received_at"]
    if received_at.utcoffset() is None:  # read back naive from Mongo
        received_at = received_at.replace(tzinfo=dt.UTC)
    try:
        response = Response.model_validate(raw["body"])
    except pydantic.ValidationError as error:
        return ExplodeResult([], [_failure("response", error)])

    context = _Context(
        route=raw["route"],
        route_code=raw["route_code"],
        direction=raw["direction"],
        queried_at=received_at.astimezone(dt.UTC),
        lineage=models.Lineage(
            collection_run_id=raw["collection_run_id"],
            snapshot_id=raw["_id"],
            snapshot_hr=response.hr,
            received_at=received_at.astimezone(dt.UTC),
        ),
    )
    result = ExplodeResult([], [])
    for raw_stop in response.ps:
        _explode_stop(raw_stop, context, result)
    return result


def prediction_document(prediction: Prediction) -> dict[str, Any]:
    """Builds the bronze document of one prediction.

    ``queried_at`` and ``captured_at`` are cut to milliseconds, the precision
    Mongo keeps.

    Args:
        prediction: The prediction.

    Returns:
        The prediction's fields plus a deterministic ``_id`` built from the
        natural key, with both points as GeoJSON.
    """
    document = prediction.model_dump(mode="python")
    for field in ("queried_at", "captured_at"):
        moment = document[field].astimezone(dt.UTC)
        document[field] = moment.replace(
            microsecond=moment.microsecond // 1000 * 1000
        )
    for field in _POINT_FIELDS:
        point: models.Point = getattr(prediction, field)
        document[field] = {
            "type": point.type,
            "coordinates": list(point.coordinates),
        }
    key_time = (
        document["queried_at"]
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )
    doc_id = f"{prediction.vehicle_id}@{prediction.stop_id}@{key_time}"
    return {"_id": doc_id, **document}


def ensure_indexes(db: pymongo.database.Database) -> None:
    """Creates the indexes of raw and bronze predictions. Safe to repeat.

    - ``raw_predictions``: only ``_id``. The unique index on ``hr_at`` of
      databases created before 2026-12-18 is dropped, as in ``store``.
    - ``predictions``: unique (``vehicle_id``, ``stop_id``, ``queried_at``)
      and an index on ``lineage.snapshot_id``.

    Args:
        db: The database of the collector.
    """
    store.drop_index_if_exists(
        db[RAW_PREDICTIONS], "collection_run_id_1_route_code_1_hr_at_1"
    )
    bronze = db[PREDICTIONS]
    bronze.create_index(
        [
            ("vehicle_id", pymongo.ASCENDING),
            ("stop_id", pymongo.ASCENDING),
            ("queried_at", pymongo.ASCENDING),
        ],
        unique=True,
    )
    bronze.create_index([("lineage.snapshot_id", pymongo.ASCENDING)])


def insert_raw(
    db: pymongo.database.Database, document: Mapping[str, Any]
) -> bool:
    """Stores a raw answer unless it is already there.

    Args:
        db: The database of the collector.
        document: Built by ``raw_document``.

    Returns:
        True if stored, False if raw already had it (never changed).
    """
    try:
        db[RAW_PREDICTIONS].insert_one(dict(document))
    except pymongo.errors.DuplicateKeyError:
        return False
    return True


def upsert_predictions(
    db: pymongo.database.Database, items: Iterable[Prediction]
) -> store.UpsertResult[Prediction]:
    """Writes predictions to bronze, first value wins, reporting conflicts.

    Args:
        db: The database of the collector. ``ensure_indexes`` must have run.
        items: Predictions of one answer (or any batch).

    Returns:
        Counts of inserted and unchanged predictions, and the conflicting
        ones.

    Raises:
        pymongo.errors.PyMongoError: On any failure other than a conflict.
    """
    return store.upsert_first_wins(
        db,
        PREDICTIONS,
        items,
        to_document=prediction_document,
        content_filter=_content_filter,
    )


class Sink(Protocol):
    """Where answers go. ``MongoSink`` in the collector, fakes in tests."""

    def prepare(self) -> None:
        """Gets storage ready (indexes)."""

    def save(
        self, raw_document: dict[str, Any], items: list[Prediction]
    ) -> SaveResult:
        """Stores the raw answer and its predictions."""


class MongoSink:
    """Raw and bronze predictions in MongoDB."""

    def __init__(self, db: pymongo.database.Database) -> None:
        """Wraps the collector database.

        Args:
            db: The database of the collector.
        """
        self._db = db

    def prepare(self) -> None:
        """Creates the indexes."""
        ensure_indexes(self._db)

    def save(
        self, raw_document: dict[str, Any], items: list[Prediction]
    ) -> SaveResult:
        """Inserts the raw answer, then upserts its predictions.

        Args:
            raw_document: Built by ``raw_document``.
            items: The predictions exploded from it.

        Returns:
            What was written.

        Raises:
            pymongo.errors.PyMongoError: If Mongo fails.
        """
        raw_inserted = insert_raw(self._db, raw_document)
        return SaveResult(
            raw_inserted=raw_inserted,
            predictions=upsert_predictions(self._db, items),
        )


class Poller:
    """Runs the prediction rounds, one slice per collection cycle."""

    def __init__(  # noqa: PLR0913 (all but two are keyword-only)
        self,
        client: api.OlhoVivoClient,
        sink: Sink,
        *,
        routes: Sequence[str],
        collection_run_id: str,
        now: Callable[[], dt.datetime],
        monotonic: Callable[[], float],
        interval_s: float = PREDICTION_INTERVAL_S,
        reserve_s: float = CALL_TIMEOUT_S,
    ) -> None:
        """Builds the poller. Nothing runs until ``poll``.

        Args:
            client: Olho Vivo API client, shared with the positions.
            sink: Where answers are stored.
            routes: Route signs to query. Empty turns predictions off.
            collection_run_id: Id of the collection run.
            now: Wall clock, aware; gives each answer its reception time.
            monotonic: The collector's clock.
            interval_s: Seconds from the start of one round to the next.
            reserve_s: No call starts with less than this left before the
                next ``/Posicao`` poll. One call timeout by default, so a
                call that hangs still ends before that poll.
        """
        self._client = client
        self._sink = sink
        self._routes = tuple(routes)
        self._run_id = collection_run_id
        self._now = now
        self._monotonic = monotonic
        self._interval_s = interval_s
        self._reserve_s = reserve_s
        self._known: set[RouteDirection] = set()
        self._queue: collections.deque[RouteDirection] = collections.deque()
        self._next_round: float | None = None
        self._ready = False

    @property
    def enabled(self) -> bool:
        """Whether there is any route to query."""
        return bool(self._routes)

    def learn(self, positions_body: Mapping[str, Any]) -> None:
        """Records the route directions found in a ``/Posicao`` body.

        Args:
            positions_body: A ``/Posicao`` body, as received.
        """
        if not self.enabled:
            return
        found = route_directions(positions_body, self._routes) - self._known
        if found:
            logger.info(
                "predictions: will query %s",
                ", ".join(
                    f"{d.route} sl {d.direction} (cl {d.route_code})"
                    for d in sorted(found)
                ),
            )
            self._known |= found

    def poll(self, cycle_start: float, next_poll_at: float) -> int:
        """Runs the due part of the current round, within the time left.

        Never raises for API or Mongo errors; they are logged.

        Args:
            cycle_start: When the collection cycle started (monotonic).
            next_poll_at: When the next ``/Posicao`` poll is due (monotonic).

        Returns:
            How many answers were stored in raw.
        """
        if not self.enabled or not self._start_round_if_due(cycle_start):
            return 0
        if not self._ensure_ready():
            return 0
        stored = 0
        deadline = next_poll_at - self._reserve_s
        while self._queue and self._monotonic() < deadline:
            stored += self._query(self._queue.popleft())
        if self._queue:
            logger.debug(
                "predictions: %d directions left for the next cycle",
                len(self._queue),
            )
        return stored

    def _start_round_if_due(self, cycle_start: float) -> bool:
        """True if a round is under way, starting one when it is due."""
        if self._queue:
            return True
        due = (
            self._next_round is None
            or cycle_start >= self._next_round - ROUND_SLACK_S
        )
        if not due:
            return False
        if not self._known:
            logger.debug(
                "predictions: no direction of %s seen yet", self._routes
            )
            return False
        self._queue.extend(sorted(self._known))
        self._next_round = cycle_start + self._interval_s
        return True

    def _ensure_ready(self) -> bool:
        if self._ready:
            return True
        try:
            self._sink.prepare()
        except pymongo.errors.PyMongoError as error:
            logger.error(
                "predictions: storage not ready, round skipped: %s",
                _describe(error),
            )
            self._queue.clear()
            return False
        self._ready = True
        return True

    def _query(self, target: RouteDirection) -> int:
        """Queries one direction and stores the answer; 1 if stored."""
        try:
            body = self._client.get_line_predictions(
                target.route_code,
                retry_policy=SINGLE_TRY,
                timeout_s=CALL_TIMEOUT_S,
            )
        except api.OlhoVivoError as error:
            logger.warning(
                "predictions of %s (cl %d) failed, next round retries: %s",
                target.route,
                target.route_code,
                _describe(error),
            )
            return 0
        raw = raw_document(
            body,
            collection_run_id=self._run_id,
            target=target,
            received_at=self._now(),
        )
        result = explode_answer(raw)
        if result.failures:
            logger.warning(
                "predictions %s: %d schema failures left out of bronze: %s",
                raw["_id"],
                len(result.failures),
                dict(collections.Counter(f.reason for f in result.failures)),
            )
        try:
            saved = self._sink.save(raw, result.predictions)
        except pymongo.errors.PyMongoError as error:
            logger.error(
                "predictions %s not stored, next round retries: %s",
                raw["_id"],
                _describe(error),
            )
            return 0
        for conflict in saved.predictions.conflicts:
            logger.warning(
                "prediction conflict, first value kept: vehicle %s at stop"
                " %d, queried at %s",
                conflict.vehicle_id,
                conflict.stop_id,
                conflict.queried_at.isoformat(),
            )
        logger.info(
            "stored predictions %s: %d new, %d unchanged%s",
            raw["_id"],
            saved.predictions.inserted,
            saved.predictions.unchanged,
            "" if saved.raw_inserted else " (raw already stored)",
        )
        return 1


@dataclasses.dataclass(frozen=True)
class _Context:
    route: str
    route_code: int
    direction: int
    queried_at: dt.datetime
    lineage: models.Lineage


_CONTENT_FIELDS = (
    "vehicle_id",
    "stop_id",
    "queried_at",
    "route",
    "route_code",
    "direction",
    "stop_name",
    "arrival_at",
    "accessible",
    "captured_at",
)
_POINT_FIELDS = ("stop_location", "location")


def _content_filter(document: Mapping[str, Any]) -> dict[str, Any]:
    """Filter that matches only a stored prediction with the same content."""
    return {
        "_id": document["_id"],
        **{field: document[field] for field in _CONTENT_FIELDS},
        **{
            f"{field}.coordinates": document[field]["coordinates"]
            for field in _POINT_FIELDS
        },
    }


def _explode_stop(
    raw_stop: Any, context: _Context, result: ExplodeResult
) -> None:
    """Appends the predictions and failures of one stop to ``result``."""
    try:
        stop = Stop.model_validate(raw_stop)
    except pydantic.ValidationError as error:
        vehicles = raw_stop.get("vs") if isinstance(raw_stop, dict) else None
        count = len(vehicles) if isinstance(vehicles, list) and vehicles else 1
        result.failures.extend(_failure("stop", error) for _ in range(count))
        return
    for raw_vehicle in stop.vs:
        try:
            vehicle = PredictedVehicle.model_validate(raw_vehicle)
        except pydantic.ValidationError as error:
            result.failures.append(_failure("vehicle", error))
            continue
        result.predictions.append(_prediction(stop, vehicle, context))


def _prediction(
    stop: Stop, vehicle: PredictedVehicle, context: _Context
) -> Prediction:
    """Builds the bronze prediction of one valid vehicle at one stop."""
    arrival = explode.resolve_hr(vehicle.t, context.queried_at)
    return Prediction(
        vehicle_id=vehicle.p,
        stop_id=stop.cp,
        queried_at=context.queried_at,
        route=context.route,
        route_code=context.route_code,
        direction=context.direction,
        stop_name=stop.np,
        stop_location=models.Point(coordinates=(stop.px, stop.py)),
        arrival_at=arrival.astimezone(dt.UTC),
        accessible=vehicle.a,
        captured_at=vehicle.ta.astimezone(dt.UTC),
        location=models.Point(coordinates=(vehicle.px, vehicle.py)),
        lineage=context.lineage,
    )


def _failure(
    scope: Scope, error: pydantic.ValidationError
) -> PredictionFailure:
    """Summarizes the first pydantic error as a failure."""
    first = error.errors()[0]
    field = ".".join(str(part) for part in first["loc"]) or "root"
    return PredictionFailure(
        scope=scope,
        reason=f"{scope}.{field}:{first['type']}",
        detail=first["msg"],
    )


def _describe(error: BaseException) -> str:
    return f"{type(error).__name__}: {error}"
