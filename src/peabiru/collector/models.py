"""Typed views of the ``GET /Posicao`` payload and of a bronze reading.

The raw models (``Snapshot``, ``Line``, ``Vehicle``) were checked against a
whole real answer (2026-12-18) and allow extra fields, so a field SPTrans adds
does not break the collector. Two are there already, ``sv`` and ``is`` in each
vehicle, always null in that answer. Nested items are kept loose
(``list[Any]``) on purpose: each line and each vehicle is validated on its own
by ``explode``, so one bad item becomes a schema failure instead of taking the
whole snapshot down.

The bronze models (``Reading`` and its parts) are what goes into the
``readings`` collection. They are strict and frozen.
"""

from typing import Annotated, Any, Literal

import pydantic

SCHEMA_VERSION = 1
"""Version of the bronze reading document. Bump it when its shape changes."""

_RAW_CONFIG = pydantic.ConfigDict(extra="allow")
_BRONZE_CONFIG = pydantic.ConfigDict(extra="forbid", frozen=True)

Latitude = Annotated[float, pydantic.Field(ge=-90, le=90)]
Longitude = Annotated[float, pydantic.Field(ge=-180, le=180)]


class Vehicle(pydantic.BaseModel):
    """One vehicle inside a line of the snapshot (item of ``vs``).

    Attributes:
        p: Vehicle prefix, the id painted on the bus. A number in ``/Posicao``
            and a string in ``/Previsao/Linha``; always a string here.
        a: Whether the vehicle is accessible.
        ta: When SPTrans captured the position. Must carry a timezone; the
            API sends UTC (``Z``), unlike ``hr``.
        py: Latitude.
        px: Longitude.
    """

    model_config = pydantic.ConfigDict(
        extra="allow", coerce_numbers_to_str=True
    )

    p: Annotated[str, pydantic.Field(min_length=1)]
    a: bool
    ta: pydantic.AwareDatetime
    py: Latitude
    px: Longitude


class Line(pydantic.BaseModel):
    """One route direction inside the snapshot (item of ``l``).

    Attributes:
        c: Full route sign, ``lt-tl`` (e.g. ``8000-10``).
        cl: Internal SPTrans code of the route direction.
        sl: Direction, 1 (main to secondary terminal) or 2 (the reverse).
        lt0: Destination sign of direction 1. The same in both directions.
        lt1: Destination sign of direction 2. The same in both directions.
        qv: Number of vehicles SPTrans says are in ``vs``.
        vs: Vehicles, validated one by one later.
    """

    model_config = _RAW_CONFIG

    c: Annotated[str, pydantic.Field(min_length=1)]
    cl: int
    sl: Literal[1, 2]
    lt0: str
    lt1: str
    qv: int
    vs: list[Any]


class Snapshot(pydantic.BaseModel):
    """The whole ``/Posicao`` response.

    Attributes:
        hr: Reference time SPTrans gives the snapshot, ``HH:MM`` in São Paulo
            local time, without a date.
        l: Lines, validated one by one later.
    """

    model_config = _RAW_CONFIG

    hr: Annotated[str, pydantic.Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
    l: list[Any]  # noqa: E741 (name comes from the API)


class Point(pydantic.BaseModel):
    """GeoJSON point, as MongoDB's ``2dsphere`` index expects it.

    Attributes:
        type: Always ``"Point"``.
        coordinates: ``(longitude, latitude)``, in this order.
    """

    model_config = _BRONZE_CONFIG

    type: Literal["Point"] = "Point"
    coordinates: tuple[Longitude, Latitude]


class Lineage(pydantic.BaseModel):
    """Where a bronze document came from.

    Attributes:
        collection_run_id: Id of the collection run.
        snapshot_id: Id of the raw snapshot that produced the document.
        snapshot_hr: ``hr`` of that snapshot.
        received_at: When Peabiru received the snapshot, in UTC.
        schema_version: Version of the bronze document shape.
    """

    model_config = _BRONZE_CONFIG

    collection_run_id: str
    snapshot_id: str
    snapshot_hr: str
    received_at: pydantic.AwareDatetime
    schema_version: int = SCHEMA_VERSION


class Reading(pydantic.BaseModel):
    """One vehicle position (glossary: leitura), as stored in bronze.

    The natural key is (``vehicle_id``, ``captured_at``).

    Attributes:
        vehicle_id: Vehicle prefix (``p``).
        route: Full route sign, ``lt-tl`` (``c``).
        route_code: Internal SPTrans code of the route direction (``cl``).
        direction: API direction ``sl``, 1 or 2. Not the GTFS
            ``direction_id``; see ADR 0011.
        accessible: Whether the vehicle is accessible (``a``).
        captured_at: When SPTrans captured the position (``ta``), in UTC.
        location: Position as a GeoJSON point.
        lineage: Where the reading came from.
    """

    model_config = _BRONZE_CONFIG

    vehicle_id: str
    route: str
    route_code: int
    direction: Literal[1, 2]
    accessible: bool
    captured_at: pydantic.AwareDatetime
    location: Point
    lineage: Lineage
