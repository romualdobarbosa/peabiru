"""Exports one collection run to files: raw, bronze and the day's GTFS.

``peabiru export <run_id> <destination>`` is the safety net of the data: the
collector VM is disposable (ADR 0002), and it is destroyed only after the
export of raw and bronze is confirmed. For now the destination is a local
directory; ``gs://`` waits for the bucket of the ``infra-gcp`` module.

What goes in ``<destination>/<run_id>/``:

- ``raw_snapshots.jsonl.gz``: the run's raw snapshots
  (``collection_run_id``).
- ``readings.jsonl.gz``: the run's bronze readings
  (``lineage.collection_run_id``).
- ``raw_predictions.jsonl.gz`` and ``predictions.jsonl.gz``: the run's raw
  and bronze arrival predictions, chosen the same way. A run without
  predictions (``PREDICTION_ROUTES`` empty) gets both files empty, count 0:
  every export has the same files, and an empty file says "none collected"
  where a missing one could mean "not exported".
- ``gtfs/<date>.zip``: the GTFS of the day the run started (ADR 0011), the
  local date of its first raw snapshot. If it is missing, the export goes
  on and the manifest says so.
- ``manifest.json``: per file, its sha256 and, for collections, the count
  and the first and last time (``received_at`` in raw, ``captured_at`` in
  bronze readings, ``queried_at`` in bronze predictions). ``min`` and
  ``max`` are null when the collection is empty.

Format. One document per line in MongoDB Extended JSON v2, canonical mode
(``bson.json_util``), gzip compressed. Canonical, not relaxed, because it
names every BSON type: relaxed mode writes an int64 as a bare number, which
comes back as an int32. With canonical, reimporting gives the very same
documents, types included. The cost is size, and gzip takes most of it back.

Determinism. Lines are sorted by ``_id`` and the gzip header has no time
nor file name, so the same data gives the same bytes and the same sha256.

Memory. Documents are streamed from the cursor to the file one at a time,
so a 24 h run with millions of readings fits.

Atomicity. Files are written to ``<run_id>.partial`` and the directory is
renamed to ``<run_id>`` at the end: a ``<run_id>`` directory is always a
complete export. A leftover ``.partial`` from a failed export is replaced.

A reading shared by two runs (see ``rebuild``) is stored once, with the
lineage of the run that wrote it first, so it goes only to that run's
export. The other run's raw still has it.

``import_run`` loads an export back into a database. It checks every
checksum first, so a corrupted export writes nothing. It lives here, next to
the format it reads, because restoring a run (to rebuild bronze or rerun the
pipeline after the VM is gone) needs it as much as the tests do.

The time of a bronze prediction is ``queried_at``, when the answer it came
from was received: it is part of its key, as ``captured_at`` is of a
reading's, and it tracks the collection clock. ``arrival_at`` is a forecast,
up to hours ahead, and ``captured_at`` is the vehicle's last position, which
can be stale; neither says when the run collected the prediction.
"""

from collections.abc import Callable, Iterable, Iterator
import dataclasses
import datetime as dt
import gzip
import hashlib
import json
import logging
import os
import pathlib
import shutil
from typing import Any

from bson import json_util
import pymongo
import pymongo.database

from peabiru import config
from peabiru.collector import explode
from peabiru.collector import loop
from peabiru.collector import predictions
from peabiru.collector import rebuild
from peabiru.collector import store

logger = logging.getLogger(__name__)

# Where the collector saves the GTFS of each day (ADR 0011).
GTFS_DIR = pathlib.Path("data/raw/gtfs")
MANIFEST = "manifest.json"
FORMAT = "MongoDB Extended JSON v2, canonical, one document per line, gzip"
JSON_OPTIONS = json_util.CANONICAL_JSON_OPTIONS.with_options(
    tz_aware=True, tzinfo=dt.UTC
)
IMPORT_BATCH = 1000
_CHUNK = 1 << 20

# Same error as the rebuild: a run without raw is almost always a typo, and
# an empty export must not pass for the backup of a run.
NoRawSnapshotsError = rebuild.NoRawSnapshotsError


class UnsupportedDestinationError(ValueError):
    """The destination is not a local directory (``gs://`` is not yet)."""


class ChecksumError(ValueError):
    """A file of the export does not match the sha256 in its manifest."""


@dataclasses.dataclass(frozen=True)
class CollectionExport:
    """How one Mongo collection goes into the export.

    Attributes:
        name: The collection, also the file name stem.
        run_field: Field holding the collection run id.
        time_field: Date field whose min and max go to the manifest.
    """

    name: str
    run_field: str
    time_field: str

    @property
    def file_name(self) -> str:
        """The file of the collection in the export."""
        return f"{self.name}.jsonl.gz"


COLLECTIONS = (
    CollectionExport(store.RAW_SNAPSHOTS, "collection_run_id", "received_at"),
    CollectionExport(
        store.READINGS, "lineage.collection_run_id", "captured_at"
    ),
    CollectionExport(
        predictions.RAW_PREDICTIONS, "collection_run_id", "received_at"
    ),
    CollectionExport(
        predictions.PREDICTIONS, "lineage.collection_run_id", "queried_at"
    ),
)


@dataclasses.dataclass(frozen=True)
class ExportResult:
    """What an export wrote.

    Attributes:
        directory: The export directory, ``<destination>/<run_id>``.
        counts: Documents exported, by collection.
        gtfs_missing: Path where the GTFS was expected and not found, or
            ``None`` if it was copied.
    """

    directory: pathlib.Path
    counts: dict[str, int]
    gtfs_missing: str | None


def export_run(
    db: pymongo.database.Database,
    collection_run_id: str,
    destination: str | os.PathLike[str],
    *,
    gtfs_dir: pathlib.Path = GTFS_DIR,
    now: Callable[[], dt.datetime] | None = None,
) -> ExportResult:
    """Writes the run's raw, bronze, GTFS and manifest to ``destination``.

    Args:
        db: The database of the collector.
        collection_run_id: Id of the collection run to export.
        destination: Local directory; the export goes in a subdirectory
            named after the run.
        gtfs_dir: Where the GTFS zips of each day are.
        now: Clock for ``exported_at`` in the manifest. Defaults to the
            system clock.

    Returns:
        Where the export went, its counts and the missing GTFS, if any.

    Raises:
        UnsupportedDestinationError: If the destination is ``gs://``.
        NoRawSnapshotsError: If the run has no raw snapshot. Nothing is
            written.
        FileExistsError: If the run was already exported there.
        pymongo.errors.PyMongoError: If Mongo fails. The ``.partial``
            directory stays behind and the next export replaces it.
    """
    if str(destination).startswith("gs://"):
        raise UnsupportedDestinationError(
            f"{destination}: gs:// is not supported yet, it waits for the "
            "bucket of the infra-gcp module; export to a local directory"
        )
    raw = db[store.RAW_SNAPSHOTS]
    first_raw = raw.find_one(
        {"collection_run_id": collection_run_id},
        sort=[("received_at", pymongo.ASCENDING), ("_id", pymongo.ASCENDING)],
    )
    if first_raw is None:
        raise NoRawSnapshotsError(collection_run_id)

    final = pathlib.Path(destination) / collection_run_id
    if final.exists():
        raise FileExistsError(f"{final} already exists")
    partial = final.with_name(f"{collection_run_id}.partial")
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir(parents=True)

    files: dict[str, dict[str, Any]] = {}
    counts: dict[str, int] = {}
    for spec in COLLECTIONS:
        entry = _write_collection(
            db[spec.name].find(
                {spec.run_field: collection_run_id},
                sort=[("_id", pymongo.ASCENDING)],
            ),
            spec,
            partial / spec.file_name,
        )
        files[spec.file_name] = entry
        counts[spec.name] = entry["count"]
        logger.info("exported %d %s", entry["count"], spec.name)

    gtfs_date = _utc(first_raw["received_at"]).astimezone(explode.SAO_PAULO)
    gtfs_source = gtfs_dir / f"{gtfs_date.date().isoformat()}.zip"
    gtfs_missing = None
    if gtfs_source.is_file():
        name = f"gtfs/{gtfs_source.name}"
        (partial / "gtfs").mkdir()
        shutil.copyfile(gtfs_source, partial / name)
        files[name] = {
            "bytes": gtfs_source.stat().st_size,
            "sha256": _sha256(partial / name),
        }
    else:
        gtfs_missing = str(gtfs_source)
        logger.warning(
            "GTFS not found at %s; exporting without it", gtfs_source
        )

    exported_at = (now or (lambda: dt.datetime.now(dt.UTC)))()
    manifest = {
        "collection_run_id": collection_run_id,
        "exported_at": _iso(exported_at),
        "format": FORMAT,
        "files": files,
        "gtfs_missing": gtfs_missing,
    }
    (partial / MANIFEST).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    partial.rename(final)
    return ExportResult(
        directory=final, counts=counts, gtfs_missing=gtfs_missing
    )


def export(
    settings: config.Settings,
    collection_run_id: str,
    destination: str | os.PathLike[str],
    *,
    gtfs_dir: pathlib.Path = GTFS_DIR,
) -> ExportResult:
    """Runs ``export_run`` against the Mongo of the settings.

    Args:
        settings: Collector settings; only ``MONGO_URI`` is used.
        collection_run_id: Id of the collection run to export.
        destination: Local directory.
        gtfs_dir: Where the GTFS zips of each day are.

    Returns:
        What the export wrote.
    """
    mongo: pymongo.MongoClient = pymongo.MongoClient(
        settings.mongo_uri,
        tz_aware=True,
        serverSelectionTimeoutMS=loop.MONGO_TIMEOUT_MS,
    )
    try:
        db = mongo.get_default_database(loop.DEFAULT_DATABASE)
        return export_run(db, collection_run_id, destination, gtfs_dir=gtfs_dir)
    finally:
        mongo.close()


def import_run(
    db: pymongo.database.Database, directory: str | os.PathLike[str]
) -> dict[str, int]:
    """Loads an export into ``db``, after checking every checksum.

    The collections get the collector indexes (``store.ensure_indexes``
    and ``predictions.ensure_indexes``), so the database works as a
    collector database. Documents already there
    with the same ``_id`` make the import fail.

    Args:
        db: The database to load into.
        directory: An export directory, the one with ``manifest.json``.

    Returns:
        Documents inserted, by collection.

    Raises:
        ChecksumError: If a file does not match the manifest. Nothing is
            written.
        pymongo.errors.BulkWriteError: If a document is already there.
    """
    directory = pathlib.Path(directory)
    manifest = json.loads((directory / MANIFEST).read_text(encoding="utf-8"))
    for name, entry in manifest["files"].items():
        if _sha256(directory / name) != entry["sha256"]:
            raise ChecksumError(f"{name} does not match the manifest")

    store.ensure_indexes(db)
    predictions.ensure_indexes(db)
    counts = {}
    for spec in COLLECTIONS:
        if spec.file_name not in manifest["files"]:
            continue
        count = 0
        for batch in _batches(_read_lines(directory / spec.file_name)):
            db[spec.name].insert_many(batch)
            count += len(batch)
        counts[spec.name] = count
    return counts


def _write_collection(
    documents: Iterable[dict[str, Any]],
    spec: CollectionExport,
    path: pathlib.Path,
) -> dict[str, Any]:
    """Streams documents to a gzip JSONL file; returns its manifest entry."""
    count = 0
    first = last = None
    with (
        path.open("wb") as file,
        gzip.GzipFile(filename="", mode="wb", fileobj=file, mtime=0) as gz,
    ):
        for document in documents:
            line = json_util.dumps(document, json_options=JSON_OPTIONS)
            gz.write(line.encode("utf-8") + b"\n")
            count += 1
            moment = _utc(document[spec.time_field])
            first = moment if first is None else min(first, moment)
            last = moment if last is None else max(last, moment)
    return {
        "collection": spec.name,
        "count": count,
        "time_field": spec.time_field,
        "min": _iso(first) if first else None,
        "max": _iso(last) if last else None,
        "sha256": _sha256(path),
    }


def _read_lines(path: pathlib.Path) -> Iterator[dict[str, Any]]:
    """The documents of a gzip JSONL file, one at a time."""
    with gzip.open(path, "rt", encoding="utf-8") as lines:
        for line in lines:
            yield json_util.loads(line, json_options=JSON_OPTIONS)


def _batches(
    documents: Iterator[dict[str, Any]],
) -> Iterator[list[dict[str, Any]]]:
    batch: list[dict[str, Any]] = []
    for document in documents:
        batch.append(document)
        if len(batch) == IMPORT_BATCH:
            yield batch
            batch = []
    if batch:
        yield batch


def _sha256(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _utc(moment: dt.datetime) -> dt.datetime:
    """The moment in UTC; a naive one read from Mongo is already UTC."""
    if moment.utcoffset() is None:
        return moment.replace(tzinfo=dt.UTC)
    return moment.astimezone(dt.UTC)


def _iso(moment: dt.datetime) -> str:
    """``2026-12-17T17:32:40.250Z``: UTC, milliseconds, as Mongo keeps it."""
    return (
        _utc(moment).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    )
