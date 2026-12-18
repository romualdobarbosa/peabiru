"""Stages the readings of an export: typed, projected, split by vehicle.

First step of the silver. It reads ``readings.jsonl.gz`` in batches and writes
``part-000.parquet``, ``part-001.parquet`` and so on, with the columns of
``SCHEMA``:

- ``x`` and ``y`` are the position in EPSG:31983, in meters. ``lon`` and
  ``lat`` stay as reported.
- ``direction_id`` is the GTFS one, 0 or 1. The API says 1 or 2 (ADR 0011),
  and this is the only place that converts it.

Parts. Jumps, trips and the forward window only look at readings of one
vehicle, so a vehicle is always whole inside one part and the next steps can
take a part at a time (``part_paths`` and ``read_part``). The part is chosen
by the CRC-32 of the vehicle id, which is the same in every process. The split
point needs whole routes instead, which ``read_routes`` gathers from all the
parts.

Checks. ``check_export`` and ``check_reference`` say whether the inputs can be
trusted. ``stage_readings`` does not call them: the command runs them first,
before writing anything.

The same export and the same number of parts give the same bytes.
"""

from collections.abc import Collection, Iterable, Iterator
import dataclasses
import datetime as dt
import hashlib
import json
import pathlib
import shutil
from typing import Any
import zlib

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.json as pajson
import pyarrow.parquet as pq
import pyproj

from peabiru.collector import explode
from peabiru.collector import export
from peabiru.reference import gtfs
from peabiru.reference import manifest
from peabiru.silver import settings

READINGS_FILE = "readings.jsonl.gz"
RAW_SNAPSHOTS_FILE = "raw_snapshots.jsonl.gz"

_TIMESTAMP = pa.timestamp("ms", tz="UTC")

SCHEMA = pa.schema(
    [
        ("reading_id", pa.string()),
        ("vehicle_id", pa.string()),
        ("route_id", pa.string()),
        ("direction_id", pa.int64()),
        ("captured_at", _TIMESTAMP),
        ("received_at", _TIMESTAMP),
        ("lon", pa.float64()),
        ("lat", pa.float64()),
        ("x", pa.float64()),
        ("y", pa.float64()),
    ]
)
"""Columns of the staged readings."""

_SORT_KEYS = [
    ("vehicle_id", "ascending"),
    ("captured_at", "ascending"),
    ("reading_id", "ascending"),
]

# The fields used from a bronze reading, in canonical Extended JSON: numbers
# and dates come as strings inside an object that names their type.
_DATE = pa.struct([("$date", pa.struct([("$numberLong", pa.string())]))])
_DOCUMENT_SCHEMA = pa.schema(
    [
        ("_id", pa.string()),
        ("vehicle_id", pa.string()),
        ("route", pa.string()),
        ("direction", pa.struct([("$numberInt", pa.string())])),
        ("captured_at", _DATE),
        (
            "location",
            pa.struct(
                [
                    (
                        "coordinates",
                        pa.list_(pa.struct([("$numberDouble", pa.string())])),
                    )
                ]
            ),
        ),
        ("lineage", pa.struct([("received_at", _DATE)])),
    ]
)
_JSON_BLOCK_BYTES = 8 << 20


class StageError(ValueError):
    """The export or the reference layers cannot be used."""


@dataclasses.dataclass(frozen=True)
class StageResult:
    """What ``stage_readings`` wrote.

    Attributes:
        directory: Where the parts are.
        parts: Number of parts.
        readings: Readings in all the parts, the count of the export.
    """

    directory: pathlib.Path
    parts: int
    readings: int


def check_export(export_dir: pathlib.Path) -> None:
    """Checks every file of an export against the sha256 in its manifest.

    Args:
        export_dir: An export directory, the one with ``manifest.json``.

    Raises:
        StageError: If there is no manifest, or a file is missing or does not
            match it.
    """
    for name, entry in _export_files(export_dir).items():
        path = export_dir / name
        if not path.is_file():
            raise StageError(f"{path} is in the export manifest but is missing")
        with path.open("rb") as file:
            digest = hashlib.file_digest(file, "sha256").hexdigest()
        if digest != entry["sha256"]:
            raise StageError(
                f"{path} does not match the sha256 in the export manifest; "
                "export the collection run again"
            )


def collection_date(export_dir: pathlib.Path) -> dt.date:
    """Returns the day of a collection run, in São Paulo local time.

    It is the day of the first raw snapshot, the same rule the export uses to
    choose the GTFS (ADR 0011).

    Args:
        export_dir: An export directory, the one with ``manifest.json``.

    Returns:
        The local date the run started.

    Raises:
        StageError: If there is no manifest, or it has no raw snapshots.
    """
    entry = _export_files(export_dir).get(RAW_SNAPSHOTS_FILE, {})
    first = entry.get("min")
    if first is None:
        raise StageError(
            f"the manifest of {export_dir} has no time for "
            f"{RAW_SNAPSHOTS_FILE}, so the day of the run is unknown"
        )
    return dt.datetime.fromisoformat(first).astimezone(explode.SAO_PAULO).date()


def check_reference(
    export_dir: pathlib.Path, reference_dir: pathlib.Path
) -> None:
    """Checks that the GTFS layers are from the day of the collection run.

    Args:
        export_dir: An export directory, the one with ``manifest.json``.
        reference_dir: Where ``peabiru reference gtfs`` wrote the layers.

    Raises:
        StageError: If a GTFS layer is from another day, or there is none.
    """
    day = collection_date(export_dir).isoformat()
    dates = {
        name: entry["date"]
        for name, entry in manifest.read(
            reference_dir / manifest.FILE_NAME
        ).items()
        if entry["source"] == gtfs.SOURCE
    }
    hint = f"run `peabiru reference gtfs {export.GTFS_DIR / day}.zip`"
    if not dates:
        raise StageError(f"{reference_dir} has no GTFS layers; {hint}")
    wrong = [
        f"{name} ({date})"
        for name, date in sorted(dates.items())
        if date != day
    ]
    if wrong:
        raise StageError(
            f"the collection run is from {day}, but these layers in "
            f"{reference_dir} come from the GTFS of another day: "
            f"{', '.join(wrong)}; {hint}"
        )


def stage_readings(
    export_dir: pathlib.Path,
    out_dir: pathlib.Path,
    *,
    parts: int = settings.STAGE_PARTS,
    batch_rows: int = settings.STAGE_BATCH_ROWS,
) -> StageResult:
    """Writes the readings of an export to ``out_dir``, one file per part.

    Files are written to ``<out_dir>.partial``, renamed at the end, so an
    ``out_dir`` is always complete. A leftover ``.partial`` is replaced.

    Args:
        export_dir: An export directory, the one with ``manifest.json``.
        out_dir: Directory to create for the parts.
        parts: How many parts to write. A part may end up empty.
        batch_rows: Readings held in memory at a time.

    Returns:
        Where the parts are and how many readings they have.

    Raises:
        FileExistsError: If ``out_dir`` already exists.
        StageError: If a reading lacks a field or has an unknown direction, or
            if the count differs from the one in the export manifest.
    """
    expected = _export_files(export_dir)[READINGS_FILE]["count"]
    if out_dir.exists():
        raise FileExistsError(f"{out_dir} already exists")
    partial = out_dir.with_name(f"{out_dir.name}.partial")
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir(parents=True)

    # An empty file is not valid JSON for pyarrow.
    documents = _read_documents(export_dir / READINGS_FILE) if expected else ()
    readings = 0
    writers = [
        pq.ParquetWriter(partial / f"part-{part:03d}.parquet", SCHEMA)
        for part in range(parts)
    ]
    try:
        for batch in _rebatch(documents, batch_rows):
            table = _to_readings(batch)
            readings += table.num_rows
            for part, rows in _split(table, parts):
                writers[part].write_table(rows)
    finally:
        for writer in writers:
            writer.close()

    if readings != expected:
        raise StageError(
            f"{export_dir / READINGS_FILE} has {readings} readings, but the "
            f"export manifest says {expected}"
        )
    partial.rename(out_dir)
    return StageResult(directory=out_dir, parts=parts, readings=readings)


def part_of(vehicle_id: str, parts: int) -> int:
    """Returns the part, from 0 to ``parts - 1``, a vehicle goes to."""
    return zlib.crc32(vehicle_id.encode("utf-8")) % parts


def part_paths(staged_dir: pathlib.Path) -> list[pathlib.Path]:
    """Returns the files written by ``stage_readings``, in order."""
    return sorted(staged_dir.glob("part-*.parquet"))


def read_part(path: pathlib.Path) -> pd.DataFrame:
    """Reads one part: all the readings of some of the vehicles.

    Args:
        path: One of ``part_paths``.

    Returns:
        The columns of ``SCHEMA``, sorted by vehicle and capture time.
    """
    return _to_frame(pq.read_table(path))


def read_routes(
    staged_dir: pathlib.Path, route_ids: Collection[str]
) -> pd.DataFrame:
    """Reads all the readings of some routes, from every part.

    Args:
        staged_dir: Directory written by ``stage_readings``.
        route_ids: The routes to read.

    Returns:
        The columns of ``SCHEMA``, sorted by vehicle and capture time.
    """
    wanted = pc.field("route_id").isin(pa.array(route_ids, pa.string()))
    return _to_frame(
        pa.concat_tables(
            pq.read_table(path, filters=wanted)
            for path in part_paths(staged_dir)
        )
    )


def _export_files(export_dir: pathlib.Path) -> dict[str, dict[str, Any]]:
    """The entries of the export manifest, by file name."""
    path = export_dir / export.MANIFEST
    if not path.is_file():
        raise StageError(f"{export_dir} is not an export: no {path.name}")
    return json.loads(path.read_text(encoding="utf-8"))["files"]


def _read_documents(path: pathlib.Path) -> Iterator[pa.RecordBatch]:
    """Streams the bronze documents of a gzip JSONL file."""
    with (
        pa.input_stream(path, compression="gzip") as stream,
        pajson.open_json(
            stream,
            read_options=pajson.ReadOptions(block_size=_JSON_BLOCK_BYTES),
            parse_options=pajson.ParseOptions(
                explicit_schema=_DOCUMENT_SCHEMA,
                unexpected_field_behavior="ignore",
            ),
        ) as reader,
    ):
        yield from reader


def _rebatch(
    batches: Iterable[pa.RecordBatch], rows: int
) -> Iterator[pa.Table]:
    """Regroups batches into tables of ``rows`` rows; the last may be short."""
    pending: pa.Table | None = None
    for batch in batches:
        table = pa.Table.from_batches([batch])
        pending = pa.concat_tables([pending, table]) if pending else table
        while pending.num_rows >= rows:
            yield pending.slice(0, rows)
            pending = pending.slice(rows)
    if pending:
        yield pending


def _to_readings(documents: pa.Table) -> pa.Table:
    """Turns bronze documents into staged readings."""
    direction = pc.struct_field(documents["direction"], "$numberInt")
    coordinates = pc.struct_field(documents["location"], "coordinates")
    lon, lat = (
        pc.struct_field(pc.list_element(coordinates, i), "$numberDouble").cast(
            pa.float64()
        )
        for i in (0, 1)
    )
    columns = {
        "reading_id": documents["_id"],
        "vehicle_id": documents["vehicle_id"],
        "route_id": documents["route"],
        "direction_id": pc.subtract(direction.cast(pa.int64()), 1),
        "captured_at": _to_timestamp(documents["captured_at"]),
        "received_at": _to_timestamp(
            pc.struct_field(documents["lineage"], "received_at")
        ),
        "lon": lon,
        "lat": lat,
    }
    for name, column in columns.items():
        if column.null_count:
            raise StageError(f"{column.null_count} readings have no {name}")
    unknown = set(pc.unique(columns["direction_id"]).to_pylist()) - {0, 1}
    if unknown:
        raise StageError(
            f"unknown API direction {min(unknown) + 1}; expected 1 or 2"
        )

    transformer = pyproj.Transformer.from_crs(
        gtfs.SOURCE_CRS, gtfs.TARGET_CRS, always_xy=True
    )
    x, y = transformer.transform(lon.to_numpy(), lat.to_numpy())
    return pa.table({**columns, "x": x, "y": y}, schema=SCHEMA)


def _to_timestamp(date: pa.ChunkedArray) -> pa.ChunkedArray:
    """Reads a canonical Extended JSON date, in UTC milliseconds."""
    return (
        pc.struct_field(date, ["$date", "$numberLong"])
        .cast(pa.int64())
        .cast(_TIMESTAMP)
    )


def _split(table: pa.Table, parts: int) -> Iterator[tuple[int, pa.Table]]:
    """Yields the rows of each part that has any."""
    vehicles = table["vehicle_id"].combine_chunks().dictionary_encode()
    part_of_vehicle = pa.array(
        [part_of(v, parts) for v in vehicles.dictionary.to_pylist()],
        pa.int64(),
    )
    part_of_row = part_of_vehicle.take(vehicles.indices)
    for part in sorted(set(part_of_vehicle.to_pylist())):
        yield part, table.filter(pc.equal(part_of_row, part))


def _to_frame(table: pa.Table) -> pd.DataFrame:
    return table.sort_by(_SORT_KEYS).to_pandas()
