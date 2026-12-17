"""Writes raw snapshots and bronze readings to MongoDB (ADR 0004).

Raw (``raw_snapshots``) is insert only: a snapshot already stored is never
touched again. Bronze (``readings``) keeps one document per natural key
(``vehicle_id``, ``captured_at``), and the first value written wins.

Document ids are deterministic, so rebuilding bronze from raw gives the very
same documents, ``_id`` included:

- raw: ``explode.snapshot_id``, ``<run id>:<local date>T<hr>``. The date
  comes from ``explode.resolve_hr``, so the same ``hr`` on two days of one
  run gives two snapshots. A body whose ``hr`` is not ``HH:MM`` is still
  stored (the spec wants every response in raw), under
  ``<run id>:received:<received_at>``.
- readings: ``<vehicle_id>@<captured_at, UTC, milliseconds>Z``.

How a reading conflict is found, in one round trip per batch: each reading
is an upsert whose filter is the whole content (key, route, direction,
accessibility, location), not just the key, with the document in
``$setOnInsert``. Same content already stored means the filter matches and
nothing changes. Different content means the filter matches nothing, the
upsert tries to insert, and the unique ``_id`` rejects it with a duplicate
key error: that error is the conflict. Lineage is left out of the
comparison, because the same reading repeated by a later snapshot is a
duplicate, not a conflict.
"""

from collections.abc import Callable, Iterable, Mapping
import copy
import dataclasses
import datetime as dt
from typing import Any

import pymongo
import pymongo.collection
import pymongo.database
import pymongo.errors

from peabiru.collector import explode
from peabiru.collector import models

RAW_SNAPSHOTS = "raw_snapshots"
READINGS = "readings"

_DUPLICATE_KEY = 11000
# Fields compared to tell a duplicate from a conflict. Lineage is not here.
_CONTENT_FIELDS = (
    "vehicle_id",
    "captured_at",
    "route",
    "route_code",
    "direction",
    "accessible",
)


@dataclasses.dataclass(frozen=True)
class UpsertResult[T]:
    """What happened to a batch of bronze items (readings or predictions).

    Attributes:
        inserted: Items whose key was new and were written.
        unchanged: Items already stored with the same content (exact
            duplicates, usually the same position repeated by a later
            snapshot). Nothing was written.
        conflicts: Items whose key was already taken by different content,
            in input order. They were not written; the first value stays.
            ``len(conflicts)`` feeds ``reading_conflicts_total``.
    """

    inserted: int
    unchanged: int
    conflicts: list[T]


def ensure_indexes(db: pymongo.database.Database) -> None:
    """Creates the indexes of raw and bronze. Safe to call on every start.

    - ``raw_snapshots``: unique (``collection_run_id``, ``hr_at``), so one
      ``hr`` is stored once per run and per day. Partial on ``hr_at`` being
      a date, because bodies with a bad ``hr`` have none.
    - ``readings``: unique (``vehicle_id``, ``captured_at``), ``2dsphere`` on
      ``location`` and an index on ``lineage.snapshot_id`` (to find the
      readings of one snapshot).

    Args:
        db: The database of the collector.
    """
    db[RAW_SNAPSHOTS].create_index(
        [
            ("collection_run_id", pymongo.ASCENDING),
            ("hr_at", pymongo.ASCENDING),
        ],
        unique=True,
        partialFilterExpression={"hr_at": {"$type": "date"}},
    )
    readings = db[READINGS]
    readings.create_index(
        [("vehicle_id", pymongo.ASCENDING), ("captured_at", pymongo.ASCENDING)],
        unique=True,
    )
    readings.create_index([("location", pymongo.GEOSPHERE)])
    readings.create_index([("lineage.snapshot_id", pymongo.ASCENDING)])


def raw_snapshot_document(
    body: Mapping[str, Any],
    *,
    collection_run_id: str,
    received_at: dt.datetime,
) -> dict[str, Any]:
    """Builds the raw document of one ``/Posicao`` response.

    Args:
        body: The JSON body, as received. Copied, never changed.
        collection_run_id: Id of the collection run.
        received_at: When Peabiru received the body. Must be aware.

    Returns:
        A document with ``_id``, ``collection_run_id``, ``hr`` (as received),
        ``hr_at`` (``hr`` with its date, in UTC, or None if ``hr`` is not
        ``HH:MM``), ``received_at`` (UTC) and ``body``.

    Raises:
        ValueError: If ``received_at`` is naive.
    """
    if received_at.utcoffset() is None:
        raise ValueError("received_at must be timezone-aware")
    received_utc = received_at.astimezone(dt.UTC)
    hr = body.get("hr")
    try:
        models.Snapshot.model_validate({"hr": hr, "l": []})
    except ValueError:
        doc_id = (
            f"{collection_run_id}:received:{received_utc:%Y-%m-%dT%H:%M:%S.%fZ}"
        )
        hr_at = None
    else:
        doc_id = explode.snapshot_id(collection_run_id, hr, received_at)
        hr_at = explode.resolve_hr(hr, received_at).astimezone(dt.UTC)
    return {
        "_id": doc_id,
        "collection_run_id": collection_run_id,
        "hr": hr,
        "hr_at": hr_at,
        "received_at": received_utc,
        "body": copy.deepcopy(dict(body)),
    }


def insert_raw_snapshot(
    db: pymongo.database.Database,
    body: Mapping[str, Any],
    *,
    collection_run_id: str,
    received_at: dt.datetime,
) -> bool:
    """Stores a ``/Posicao`` response in raw, unless it is already there.

    Args:
        db: The database of the collector.
        body: The JSON body, as received.
        collection_run_id: Id of the collection run.
        received_at: When Peabiru received the body. Must be aware.

    Returns:
        True if the snapshot was stored, False if this run already had it.
        The stored copy is never changed.
    """
    document = raw_snapshot_document(
        body, collection_run_id=collection_run_id, received_at=received_at
    )
    try:
        db[RAW_SNAPSHOTS].insert_one(document)
    except pymongo.errors.DuplicateKeyError:
        return False
    return True


def reading_document(reading: models.Reading) -> dict[str, Any]:
    """Builds the bronze document of one reading.

    ``captured_at`` is cut to milliseconds, the precision Mongo keeps, so
    the key written is the key read back.

    Args:
        reading: The reading.

    Returns:
        The reading's fields plus a deterministic ``_id`` built from the
        natural key, with ``location`` as a GeoJSON point.
    """
    document = reading.model_dump(mode="python")
    captured = reading.captured_at.astimezone(dt.UTC)
    captured = captured.replace(microsecond=captured.microsecond // 1000 * 1000)
    document["captured_at"] = captured
    document["location"] = {
        "type": reading.location.type,
        "coordinates": list(reading.location.coordinates),
    }
    key_time = captured.isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )
    return {"_id": f"{reading.vehicle_id}@{key_time}", **document}


def upsert_readings(
    db: pymongo.database.Database, readings: Iterable[models.Reading]
) -> UpsertResult[models.Reading]:
    """Writes readings to bronze, first value wins, reporting conflicts.

    Args:
        db: The database of the collector. ``ensure_indexes`` must have run.
        readings: Readings of one snapshot (or any batch).

    Returns:
        Counts of inserted and unchanged readings, and the conflicting ones.

    Raises:
        pymongo.errors.PyMongoError: On any failure other than a conflict.
    """
    return upsert_first_wins(
        db,
        READINGS,
        readings,
        to_document=reading_document,
        content_filter=_content_filter,
    )


def upsert_first_wins[T](
    db: pymongo.database.Database,
    collection: str,
    items: Iterable[T],
    *,
    to_document: Callable[[T], dict[str, Any]],
    content_filter: Callable[[Mapping[str, Any]], dict[str, Any]],
) -> UpsertResult[T]:
    """Upserts bronze items by ``_id``, first value wins, reporting conflicts.

    The strategy described in the module docstring, for any bronze
    collection. All items go in one unordered bulk write. Inside the batch,
    a key seen twice is settled here, in input order, before going to
    Mongo, so the result does not depend on the order Mongo applies the
    writes.

    Args:
        db: The database of the collector. Not touched for an empty batch.
        collection: Name of the bronze collection.
        items: Items of one batch.
        to_document: Builds the document of an item, deterministic ``_id``
            included.
        content_filter: Filter that matches only a stored document with the
            same ``_id`` and content as the given one (lineage left out).

    Returns:
        Counts of inserted and unchanged items, and the conflicting ones.

    Raises:
        pymongo.errors.PyMongoError: On any failure other than a conflict.
    """
    first_by_id: dict[str, dict[str, Any]] = {}
    to_write: list[tuple[int, T, dict[str, Any]]] = []
    conflicts_at: dict[int, T] = {}
    unchanged = 0
    for position, item in enumerate(items):
        document = to_document(item)
        first = first_by_id.get(document["_id"])
        if first is None:
            first_by_id[document["_id"]] = document
            to_write.append((position, item, document))
        elif content_filter(first) == content_filter(document):
            unchanged += 1
        else:
            conflicts_at[position] = item

    if not to_write:
        return UpsertResult(
            inserted=0,
            unchanged=unchanged,
            conflicts=list(conflicts_at.values()),
        )

    upserted, matched, rejected = _bulk_upsert(
        db[collection],
        [document for _, _, document in to_write],
        content_filter,
    )
    # Conflicts with stored documents are reported in input order too, so
    # they are merged with the in-batch ones by input position.
    for index in rejected:
        position, item, _ = to_write[index]
        conflicts_at[position] = item
    return UpsertResult(
        inserted=upserted,
        unchanged=unchanged + matched,
        conflicts=[conflicts_at[p] for p in sorted(conflicts_at)],
    )


def _bulk_upsert(
    collection: pymongo.collection.Collection,
    documents: list[dict[str, Any]],
    content_filter: Callable[[Mapping[str, Any]], dict[str, Any]],
) -> tuple[int, int, list[int]]:
    """Runs the upserts; returns upserted, matched and conflicting indexes."""
    operations = [
        pymongo.UpdateOne(
            content_filter(document), {"$setOnInsert": document}, upsert=True
        )
        for document in documents
    ]
    try:
        result = collection.bulk_write(operations, ordered=False)
    except pymongo.errors.BulkWriteError as error:
        details = error.details
        others = [
            e for e in details["writeErrors"] if e["code"] != _DUPLICATE_KEY
        ]
        if others or details.get("writeConcernErrors"):
            raise
        rejected = sorted(e["index"] for e in details["writeErrors"])
        return details["nUpserted"], details["nMatched"], rejected
    return result.upserted_count, result.matched_count, []


def _content_filter(document: Mapping[str, Any]) -> dict[str, Any]:
    """Filter that matches only a stored reading with the same content."""
    content = {field: document[field] for field in _CONTENT_FIELDS}
    return {
        "_id": document["_id"],
        **content,
        "location.coordinates": document["location"]["coordinates"],
    }
