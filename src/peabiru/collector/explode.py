"""Pure functions that turn a ``/Posicao`` snapshot into bronze readings.

Nothing here does I/O. The same code runs during a collection run and in
``peabiru rebuild-bronze``, so given the same raw snapshot it must always
produce the same readings and failures.

What identifies a response. ``hr`` only names a minute, and the positions can
change within it (ADR 0006). So:

- ``content_hash`` is what tells whether a polled body brought anything new.
  It covers ``l`` (lines and vehicles) and leaves ``hr`` out.
- ``snapshot_id`` is built from the reception time, in UTC milliseconds.

``hr`` is ``HH:MM`` in São Paulo local time, with no date. ``resolve_hr``
gives it one by picking, among the day before, the same day and the day
after the reception date, the one closest to the reception time. A snapshot
with ``hr`` ``23:59`` received at 00:00:20 gets the previous day.

São Paulo has had no daylight saving time since 2019, so local time is a
fixed UTC-3. If DST comes back, ``SAO_PAULO`` must become a real time zone.
"""

from collections.abc import Mapping
import dataclasses
import datetime as dt
import hashlib
import json
from typing import Any, Literal

import pydantic

from peabiru.collector import models

SAO_PAULO = dt.timezone(dt.timedelta(hours=-3), "America/Sao_Paulo")
"""São Paulo local time, the zone of ``hr``."""

Scope = Literal["snapshot", "line", "vehicle"]


@dataclasses.dataclass(frozen=True)
class SchemaFailure:
    """A part of the snapshot that failed validation and stays out of bronze.

    Attributes:
        scope: Which level failed. A line failure is reported once per vehicle
            of that line, so every vehicle in raw is either a reading or a
            failure.
        reason: Short, low-cardinality reason, ``<scope>.<field>:<error type>``
            (e.g. ``vehicle.ta:datetime_from_date_parsing``). Fit for a metric
            label.
        detail: Human-readable message from pydantic, for logs.
        line_index: Position of the line in ``l``, or None for the snapshot.
        vehicle_index: Position of the vehicle in ``vs``, or None when the
            failure is not about one vehicle.
        raw: The item that failed, as received (for logs).
    """

    scope: Scope
    reason: str
    detail: str
    line_index: int | None = None
    vehicle_index: int | None = None
    raw: Any = None


@dataclasses.dataclass(frozen=True)
class ExplodeResult:
    """Readings and failures from one snapshot.

    Attributes:
        readings: One reading per valid vehicle, in snapshot order.
        failures: One failure per invalid vehicle (or line, or snapshot).
    """

    readings: list[models.Reading]
    failures: list[SchemaFailure]


def content_hash(body: Mapping[str, Any]) -> str:
    """Hashes what a ``/Posicao`` body says about lines and vehicles.

    Two bodies that differ only in ``hr`` have the same hash. When ``l`` is
    missing or is not a list, the rest of the body is hashed instead, so
    that different malformed answers are still told apart.

    Args:
        body: The JSON body, as received.

    Returns:
        SHA-256, in hex, of the content as JSON with sorted keys.
    """
    lines = body.get("l")
    content = (
        lines
        if isinstance(lines, list)
        else {key: value for key, value in body.items() if key != "hr"}
    )
    text = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def resolve_hr(hr: str, received_at: dt.datetime) -> dt.datetime:
    """Gives ``hr`` a date, using the time the snapshot was received.

    Args:
        hr: ``HH:MM`` in São Paulo local time.
        received_at: When Peabiru received the snapshot. Must be aware.

    Returns:
        The ``hr`` as an aware datetime in São Paulo time, on the day (before,
        same or after the reception date) that puts it closest to
        ``received_at``.

    Raises:
        ValueError: If ``hr`` is not ``HH:MM`` or ``received_at`` is naive.
    """
    _require_aware(received_at)
    if len(hr) != len("HH:MM"):
        raise ValueError(f"hr must be HH:MM, got {hr!r}")
    clock = dt.time.fromisoformat(hr)
    received_local = received_at.astimezone(SAO_PAULO)
    candidates = (
        dt.datetime.combine(
            received_local.date() + dt.timedelta(days=offset),
            clock,
            tzinfo=SAO_PAULO,
        )
        for offset in (-1, 0, 1)
    )
    return min(candidates, key=lambda c: abs(c - received_local))


def snapshot_id(collection_run_id: str, received_at: dt.datetime) -> str:
    """Builds the id of a raw snapshot, deterministic from raw data.

    The time is cut to milliseconds, the precision Mongo keeps, so the id
    is the same when ``received_at`` is read back from raw.

    Args:
        collection_run_id: Id of the collection run.
        received_at: When Peabiru received the snapshot. Must be aware.

    Returns:
        ``<collection_run_id>:<received_at, UTC, milliseconds>Z``, e.g.
        ``2026-12-17:2026-12-17T17:03:40.123Z``.

    Raises:
        ValueError: If ``received_at`` is naive.
    """
    _require_aware(received_at)
    received = received_at.astimezone(dt.UTC).replace(tzinfo=None)
    return f"{collection_run_id}:{received.isoformat(timespec='milliseconds')}Z"


def explode(
    body: Mapping[str, Any],
    *,
    collection_run_id: str,
    received_at: dt.datetime,
    raw_id: str | None = None,
) -> ExplodeResult:
    """Turns a ``/Posicao`` response into readings and schema failures.

    A bad vehicle, or a bad line, never stops the others. A bad snapshot
    (missing or malformed ``hr`` or ``l``) gives one failure and no readings.

    Args:
        body: The JSON body of ``/Posicao``, as stored in raw. Not changed.
        collection_run_id: Id of the collection run.
        received_at: When Peabiru received the snapshot. Must be aware.
        raw_id: ``_id`` of the snapshot in raw, for the lineage. By default
            ``snapshot_id`` of the other arguments; the rebuild passes the
            stored one, which has another format in raw older than
            2026-12-18.

    Returns:
        The readings, in snapshot order, and the failures.

    Raises:
        ValueError: If ``received_at`` is naive.
    """
    _require_aware(received_at)
    try:
        snapshot = models.Snapshot.model_validate(body)
    except pydantic.ValidationError as error:
        return ExplodeResult(
            readings=[],
            failures=[_failure("snapshot", error, raw=None)],
        )

    lineage = models.Lineage(
        collection_run_id=collection_run_id,
        snapshot_id=raw_id or snapshot_id(collection_run_id, received_at),
        snapshot_hr=snapshot.hr,
        received_at=received_at.astimezone(dt.UTC),
    )
    readings: list[models.Reading] = []
    failures: list[SchemaFailure] = []
    for line_index, raw_line in enumerate(snapshot.l):
        _explode_line(raw_line, line_index, lineage, readings, failures)
    return ExplodeResult(readings=readings, failures=failures)


def _explode_line(
    raw_line: Any,
    line_index: int,
    lineage: models.Lineage,
    readings: list[models.Reading],
    failures: list[SchemaFailure],
) -> None:
    """Appends the readings and failures of one line to the given lists."""
    try:
        line = models.Line.model_validate(raw_line)
    except pydantic.ValidationError as error:
        vehicles = raw_line.get("vs") if isinstance(raw_line, dict) else None
        if not isinstance(vehicles, list):
            failures.append(
                _failure("line", error, raw=raw_line, line_index=line_index)
            )
            return
        failures.extend(
            _failure(
                "line",
                error,
                raw=raw_vehicle,
                line_index=line_index,
                vehicle_index=vehicle_index,
            )
            for vehicle_index, raw_vehicle in enumerate(vehicles)
        )
        return

    for vehicle_index, raw_vehicle in enumerate(line.vs):
        try:
            vehicle = models.Vehicle.model_validate(raw_vehicle)
        except pydantic.ValidationError as error:
            failures.append(
                _failure(
                    "vehicle",
                    error,
                    raw=raw_vehicle,
                    line_index=line_index,
                    vehicle_index=vehicle_index,
                )
            )
            continue
        readings.append(_reading(line, vehicle, lineage))


def _reading(
    line: models.Line, vehicle: models.Vehicle, lineage: models.Lineage
) -> models.Reading:
    """Builds the bronze reading of one valid vehicle."""
    return models.Reading(
        vehicle_id=vehicle.p,
        route=line.c,
        route_code=line.cl,
        direction=line.sl,
        accessible=vehicle.a,
        captured_at=vehicle.ta.astimezone(dt.UTC),
        location=models.Point(coordinates=(vehicle.px, vehicle.py)),
        lineage=lineage,
    )


def _failure(
    scope: Scope,
    error: pydantic.ValidationError,
    *,
    raw: Any,
    line_index: int | None = None,
    vehicle_index: int | None = None,
) -> SchemaFailure:
    """Summarizes the first pydantic error as a schema failure."""
    first = error.errors()[0]
    field = ".".join(str(part) for part in first["loc"]) or "root"
    return SchemaFailure(
        scope=scope,
        reason=f"{scope}.{field}:{first['type']}",
        detail=first["msg"],
        line_index=line_index,
        vehicle_index=vehicle_index,
        raw=raw,
    )


def _require_aware(received_at: dt.datetime) -> None:
    """Raises ValueError if ``received_at`` has no time zone."""
    if received_at.utcoffset() is None:
        raise ValueError("received_at must be timezone-aware")
