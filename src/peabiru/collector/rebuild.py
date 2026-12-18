"""Drops and rebuilds the bronze of one collection run from its raw.

``peabiru rebuild-bronze <run_id>`` is how bronze is fixed after a bug in
the explosion or in bronze writes (ADR 0004): raw is the source of truth and
bronze can always be made again from it.

It runs the very code of the collection, in the same order:

1. Deletes the readings whose lineage points to the run
   (``lineage.collection_run_id``). Raw is never touched.
2. Reads the run's raw snapshots in ``received_at`` order (ties broken by
   ``_id``), the order the collector saved them.
3. Passes each body through ``explode.explode`` with the ``received_at``
   and ``_id`` stored in raw, and writes the readings with
   ``store.upsert_readings``, one batch per snapshot, as
   ``loop.MongoSink.save`` does. Snapshots whose ``hr`` is not ``HH:MM`` go
   through too; as during collection they only give a schema failure.

Same input, same order and same code give the same documents, ``_id`` and
lineage included, and the same conflicts: the first value wins again.

A reading shared by two runs. A reading ``_id`` is its natural key
(``vehicle_id``, ``captured_at``), without the run, so a reading repeated by
another run (around midnight, or two runs at the same time) is stored once,
with the lineage of the run that wrote it first. The other run only counted
it as unchanged (or as a conflict). The rebuild keeps that:

- Rebuilding the run that does not own the reading leaves it alone: it is
  not deleted, and the replay finds it stored, as the collection did.
- Rebuilding the run that owns it deletes it and writes it back with the
  same lineage, because that run's raw still has it.

The one way to change an owner is to rebuild a run while another run that
shares keys with it is collecting: in the window between the delete and the
replay, the other run could write the reading first. Do not rebuild a run
while a run of the neighbouring day is collecting.

Bronze predictions are rebuilt the same way, after the readings: the
run's ``predictions`` are deleted (by ``lineage.collection_run_id``), and
its ``raw_predictions`` replayed in ``received_at`` order through
``predictions.explode_answer`` and ``predictions.upsert_predictions``, one
batch per answer, as ``predictions.MongoSink.save`` does. The ownership
rule above holds for them too: a prediction ``_id`` has no run in it.
"""

from collections.abc import Iterator
import dataclasses
import datetime as dt
import logging
from typing import Any

import pymongo
import pymongo.database

from peabiru import config
from peabiru.collector import explode
from peabiru.collector import loop
from peabiru.collector import predictions
from peabiru.collector import store

logger = logging.getLogger(__name__)


class NoRawSnapshotsError(LookupError):
    """The collection run has no raw snapshot, so nothing can be rebuilt.

    Raised before anything is deleted: a mistyped run id must not wipe
    bronze that raw cannot give back.
    """

    def __init__(self, collection_run_id: str) -> None:
        """Builds the error.

        Args:
            collection_run_id: The run that has no raw snapshot.
        """
        super().__init__(
            f"collection run {collection_run_id!r} has no raw snapshots"
        )
        self.collection_run_id = collection_run_id


@dataclasses.dataclass(frozen=True)
class RebuildResult:
    """What a rebuild did.

    Attributes:
        raw_snapshots: Raw snapshots read and replayed.
        readings_deleted: Readings of the run deleted before the replay.
        readings_inserted: Readings written to bronze.
        readings_unchanged: Readings already stored with the same content:
            repeated by a later snapshot, or owned by another run.
        schema_failures: Vehicles, lines or snapshots left out of bronze by
            validation.
        conflicts: Readings whose key was taken by different content. The
            first value stayed.
        raw_predictions: Raw prediction answers read and replayed.
        predictions_deleted: Predictions of the run deleted before the
            replay.
        predictions_inserted: Predictions written to bronze.
        predictions_unchanged: Predictions already stored with the same
            content.
        prediction_schema_failures: Vehicles, stops or answers left out of
            bronze predictions by validation.
        prediction_conflicts: Predictions whose key was taken by different
            content. The first value stayed.
    """

    raw_snapshots: int
    readings_deleted: int
    readings_inserted: int
    readings_unchanged: int
    schema_failures: int
    conflicts: int
    raw_predictions: int = 0
    predictions_deleted: int = 0
    predictions_inserted: int = 0
    predictions_unchanged: int = 0
    prediction_schema_failures: int = 0
    prediction_conflicts: int = 0


def rebuild_bronze(
    db: pymongo.database.Database, collection_run_id: str
) -> RebuildResult:
    """Deletes the run's bronze and replays its raw through the collector code.

    Args:
        db: The database of the collector.
        collection_run_id: Id of the collection run to rebuild.

    Returns:
        Counts of what was read, deleted and written.

    Raises:
        NoRawSnapshotsError: If the run has no raw snapshot. Nothing is
            deleted.
        pymongo.errors.PyMongoError: If Mongo fails. Running again finishes
            the job, since the rebuild starts by deleting.
    """
    raw = db[store.RAW_SNAPSHOTS]
    if (
        raw.count_documents({"collection_run_id": collection_run_id}, limit=1)
        == 0
    ):
        raise NoRawSnapshotsError(collection_run_id)

    store.ensure_indexes(db)
    deleted = (
        db[store.READINGS]
        .delete_many({"lineage.collection_run_id": collection_run_id})
        .deleted_count
    )
    logger.info(
        "collection run %s: deleted %d readings, replaying raw",
        collection_run_id,
        deleted,
    )

    snapshots = inserted = unchanged = failures = conflicts = 0
    for document in _raw_snapshots(db, collection_run_id):
        result = explode.explode(
            document["body"],
            collection_run_id=collection_run_id,
            received_at=_aware(document["received_at"]),
            raw_id=document["_id"],
        )
        written = store.upsert_readings(db, result.readings)
        snapshots += 1
        inserted += written.inserted
        unchanged += written.unchanged
        failures += len(result.failures)
        conflicts += len(written.conflicts)

    return RebuildResult(
        raw_snapshots=snapshots,
        readings_deleted=deleted,
        readings_inserted=inserted,
        readings_unchanged=unchanged,
        schema_failures=failures,
        conflicts=conflicts,
        **_rebuild_predictions(db, collection_run_id),
    )


def _rebuild_predictions(
    db: pymongo.database.Database, collection_run_id: str
) -> dict[str, int]:
    """Deletes the run's bronze predictions and replays its raw answers.

    Returns:
        The prediction fields of ``RebuildResult``.
    """
    predictions.ensure_indexes(db)
    deleted = (
        db[predictions.PREDICTIONS]
        .delete_many({"lineage.collection_run_id": collection_run_id})
        .deleted_count
    )
    answers = inserted = unchanged = failures = conflicts = 0
    for document in db[predictions.RAW_PREDICTIONS].find(
        {"collection_run_id": collection_run_id},
        sort=[("received_at", pymongo.ASCENDING), ("_id", pymongo.ASCENDING)],
    ):
        result = predictions.explode_answer(document)
        written = predictions.upsert_predictions(db, result.predictions)
        answers += 1
        inserted += written.inserted
        unchanged += written.unchanged
        failures += len(result.failures)
        conflicts += len(written.conflicts)
    logger.info(
        "collection run %s: deleted %d predictions, replayed %d answers",
        collection_run_id,
        deleted,
        answers,
    )
    return {
        "raw_predictions": answers,
        "predictions_deleted": deleted,
        "predictions_inserted": inserted,
        "predictions_unchanged": unchanged,
        "prediction_schema_failures": failures,
        "prediction_conflicts": conflicts,
    }


def rebuild(settings: config.Settings, collection_run_id: str) -> RebuildResult:
    """Runs ``rebuild_bronze`` against the Mongo of the settings.

    Args:
        settings: Collector settings; only ``MONGO_URI`` is used.
        collection_run_id: Id of the collection run to rebuild.

    Returns:
        What the rebuild did.
    """
    mongo: pymongo.MongoClient = pymongo.MongoClient(
        settings.mongo_uri,
        tz_aware=True,
        serverSelectionTimeoutMS=loop.MONGO_TIMEOUT_MS,
    )
    try:
        db = mongo.get_default_database(loop.DEFAULT_DATABASE)
        return rebuild_bronze(db, collection_run_id)
    finally:
        mongo.close()


def _raw_snapshots(
    db: pymongo.database.Database, collection_run_id: str
) -> Iterator[dict[str, Any]]:
    """The run's raw snapshots, in the order the collector saved them."""
    return db[store.RAW_SNAPSHOTS].find(
        {"collection_run_id": collection_run_id},
        sort=[("received_at", pymongo.ASCENDING), ("_id", pymongo.ASCENDING)],
    )


def _aware(moment: dt.datetime) -> dt.datetime:
    """Marks a stored ``received_at`` as UTC if the client read it naive."""
    return (
        moment
        if moment.utcoffset() is not None
        else moment.replace(tzinfo=dt.UTC)
    )
