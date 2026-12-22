"""Exports the gold tables of a collection run to local Parquet files.

``peabiru export-gold <run_id>`` reads the tables of docs/spec/SPEC-gold.md
from the dataset ``peabiru_<run_id>`` and writes one Parquet file per table in
``data/gold/<run_id>/``, with ``manifest.json``. The files are what the site
and the README use, so they last after the sandbox deletes the tables.

Reading. Each table is read whole with ``list_rows``, the same call as the
preview of the console. It runs no query: nothing is processed or billed, no
result table is created, and it needs neither the BigQuery Storage API nor
``google-cloud-bigquery-storage``. The rows a table has, according to
BigQuery, are checked against the rows read and the rows written.

Same content. BigQuery returns the rows in no set order, so each table is
sorted by its key (``KEYS``) and then by its other columns. The values are not
rounded: two exports of the same built tables read the same stored values and
write the same bytes, whatever the order of the rows. A new ``dbt build`` may
change the last digits of float sums, such as those of ``route_wait_hourly``,
because the order of the additions changes; ``built_at`` in the manifest tells
the two builds apart. The bytes also depend on the version of pyarrow, which
the lock file sets.

Types. ``DATE`` is a date, ``TIMESTAMP`` is in microseconds and UTC, and the
arrays of ``replay_trips`` are lists. ``GEOGRAPHY`` is WKB in GeoParquet 1.1,
longitude first, in OGC:CRS84 (the default of GeoParquet, the same as WGS 84
with longitude first). ``geopandas.read_parquet`` and DuckDB read it as a
geometry. BigQuery joins the vertices along the sphere and GeoParquet, by
default, along the plane. The file does not say ``"edges": "spherical"``,
because geopandas warns about it at every read and then ignores it; the
vertices of a route are tens of meters apart, where the two hardly differ.

Manifest. ``manifest.json`` has the run, the dataset, the window of the
collection, when it was exported and, for each table, its file, rows, size,
SHA-256, sort key and when BigQuery last changed it. Only ``exported_at``
changes between two exports of the same build.

Window. ``window`` has the ``start`` and ``end`` of the collection run: when
the first and the last raw snapshots arrived, from the manifest that ``peabiru
export`` wrote. The readings do not tell it, because the API may give positions
captured hours before the collection began. It is read before BigQuery is
reached.

Complete or absent. Everything is written to ``<run_id>.partial`` and renamed
to ``<run_id>`` at the end, as the silver does. If anything fails, the partial
folder is removed and a previous export stays as it was, so a folder with the
name of the run always has every table and its manifest.
"""

from collections.abc import Collection, Mapping
import dataclasses
import datetime as dt
import hashlib
import json
import pathlib
import shutil
from typing import Protocol

from google.api_core import exceptions as api_exceptions
from google.auth import exceptions as auth_exceptions
from google.cloud import bigquery
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

from peabiru.collector import export as collector_export
from peabiru.gold import load
from peabiru.silver import build
from peabiru.silver import stage

MANIFEST_FILE = "manifest.json"

KEYS = {
    "stop_passages": ("trip_key", "stop_sequence"),
    "headways": ("trip_key", "stop_sequence"),
    "route_speed_hourly": ("route_id", "direction_id", "local_date", "hour"),
    "corridor_speed_hourly": ("corridor_id", "local_date", "hour"),
    "route_wait_hourly": ("route_id", "direction_id", "local_date", "hour"),
    "prediction_errors": ("prediction_key",),
    "prediction_accuracy": ("route_id", "lead_from_min"),
    "replay_trips": ("trip_key",),
    "route_directions": ("route_id", "direction_id"),
    "stops": ("route_id", "direction_id", "stop_sequence"),
    "corridors": ("corridor_id",),
}
"""The tables exported, in order, with the columns that sort them."""

_COMPRESSION = "zstd"
_GEOPARQUET_VERSION = "1.1.0"


class ExportError(ValueError):
    """The gold cannot be exported."""


@dataclasses.dataclass(frozen=True)
class TableInfo:
    """A table as BigQuery describes it before reading.

    Attributes:
        rows: How many rows it has.
        built_at: When it last changed, in ISO 8601 and UTC.
        geography: Its ``GEOGRAPHY`` columns, which come as WKT.
    """

    rows: int
    built_at: str
    geography: tuple[str, ...] = ()


class Source(Protocol):
    """Where the tables come from."""

    def describe(self, names: Collection[str]) -> Mapping[str, TableInfo]:
        """Returns each table, or raises ExportError if one is missing."""
        ...

    def read(self, name: str) -> pa.Table:
        """Returns every row of a table, in any order."""
        ...


@dataclasses.dataclass(frozen=True)
class ExportedTable:
    """A table written to its Parquet file."""

    name: str
    path: pathlib.Path
    rows: int
    size_bytes: int


@dataclasses.dataclass(frozen=True)
class ExportResult:
    """What ``export`` wrote.

    Attributes:
        directory: The folder of the run.
        dataset: The dataset the tables came from.
        tables: The tables, in the order of ``KEYS``.
    """

    directory: pathlib.Path
    dataset: str
    tables: list[ExportedTable]


class BigQuerySource:
    """Reads the tables of a dataset without running a query."""

    def __init__(self, client: bigquery.Client, dataset: str) -> None:
        """Reads from ``dataset`` with ``client``."""
        self._client = client
        self._dataset = dataset
        self._tables: dict[str, bigquery.Table] = {}

    def describe(self, names: Collection[str]) -> dict[str, TableInfo]:
        """Returns each table, or raises ExportError if one is missing."""
        try:
            self._client.get_dataset(self._dataset)
        except api_exceptions.NotFound as error:
            raise ExportError(
                f"there is no dataset {self._dataset}; run `peabiru load` and "
                "`dbt build` for this run"
            ) from error
        missing = []
        for name in names:
            try:
                self._tables[name] = self._client.get_table(
                    f"{self._dataset}.{name}"
                )
            except api_exceptions.NotFound:
                missing.append(name)
        if missing:
            raise ExportError(
                f"{self._dataset} has no {', '.join(missing)}; run `dbt build`"
            )
        return {
            name: TableInfo(
                rows=table.num_rows,
                built_at=_iso(table.modified),
                geography=tuple(
                    field.name
                    for field in table.schema
                    if field.field_type == "GEOGRAPHY"
                ),
            )
            for name, table in self._tables.items()
            if name in names
        }

    def read(self, name: str) -> pa.Table:
        """Returns every row of a table, in any order."""
        rows = self._client.list_rows(self._tables[name])
        return rows.to_arrow(create_bqstorage_client=False)


def export_gold(
    run_id: str,
    project: str,
    out_dir: pathlib.Path,
    export_dir: pathlib.Path,
) -> ExportResult:
    """Exports the gold of a collection run from BigQuery.

    Args:
        run_id: The collection run id.
        project: The id of the Google Cloud project.
        out_dir: Where to create the folder of the run.
        export_dir: Where ``peabiru export`` wrote the folder of the run.

    Returns:
        What was written.

    Raises:
        ExportError: If the run id cannot name a dataset, the window of the
            collection is not in ``export_dir``, BigQuery cannot be
            reached, a table is missing, or the rows do not match. Nothing is
            left in ``out_dir`` then, and a previous export stays as it was.
        OSError: If writing fails, with the same guarantee.
    """
    try:
        dataset = load.dataset_name(run_id)
    except load.LoadError as error:
        raise ExportError(str(error)) from error
    window = read_window(export_dir, run_id)
    try:
        with bigquery.Client(project=project, location=load.LOCATION) as client:
            return export(
                BigQuerySource(client, dataset), run_id, out_dir, window=window
            )
    except (
        api_exceptions.GoogleAPIError,
        auth_exceptions.GoogleAuthError,
    ) as error:
        raise ExportError(
            f"the export of {dataset} stopped: {error}; nothing was written"
        ) from error


def export(
    source: Source,
    run_id: str,
    out_dir: pathlib.Path,
    *,
    window: Mapping[str, str],
    now: dt.datetime | None = None,
) -> ExportResult:
    """Writes every table of ``KEYS`` from a source.

    Args:
        source: Where the tables come from.
        run_id: The collection run id, which names the folder.
        out_dir: Where to create the folder of the run.
        window: What ``read_window`` returned, for the manifest.
        now: When the export happens, for the manifest; the current time if
            None.

    Returns:
        What was written.

    Raises:
        ExportError: If a table is missing or the rows do not match.
        OSError: If writing fails.

        For any of them, nothing is left in ``out_dir`` and a previous export
        stays as it was.
    """
    try:
        dataset = load.dataset_name(run_id)
    except load.LoadError as error:
        raise ExportError(str(error)) from error
    infos = source.describe(list(KEYS))
    exported_at = _iso(now or dt.datetime.now(dt.UTC))

    directory = out_dir / run_id
    partial = out_dir / f"{run_id}{build._PARTIAL}"
    build._recover(directory)
    if partial.exists():
        shutil.rmtree(partial)
    try:
        partial.mkdir(parents=True)
        tables = []
        entries = {}
        for name, key in KEYS.items():
            info = infos[name]
            table = _arrange(name, source.read(name), info, key)
            path = partial / f"{name}.parquet"
            _write(table, path, info.geography)
            written = pq.read_metadata(path).num_rows
            if written != info.rows:
                raise ExportError(
                    f"{name} has {info.rows} rows in BigQuery and {written} "
                    "in the file"
                )
            size = path.stat().st_size
            tables.append(
                ExportedTable(name, directory / path.name, written, size)
            )
            entries[name] = {
                "file": path.name,
                "rows": written,
                "size_bytes": size,
                "sha256": _sha256(path),
                "sort_key": list(key),
                "built_at": info.built_at,
            }
        manifest = {
            "run_id": run_id,
            "dataset": dataset,
            "window": dict(window),
            "exported_at": exported_at,
            "tables": entries,
        }
        text = json.dumps(manifest, ensure_ascii=False, indent=2)
        (partial / MANIFEST_FILE).write_text(text + "\n", encoding="utf-8")
        build._replace(partial, directory)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    return ExportResult(directory=directory, dataset=dataset, tables=tables)


def read_window(export_dir: pathlib.Path, run_id: str) -> dict[str, str]:
    """Returns when a collection run began and ended.

    Args:
        export_dir: Where ``peabiru export`` wrote the folder of the run.
        run_id: The collection run id.

    Returns:
        ``start`` and ``end``, in ISO 8601 and UTC: when the first and the last
        raw snapshots arrived.

    Raises:
        ExportError: If the manifest of the export is missing or does not have
            them.
    """
    path = export_dir / run_id / collector_export.MANIFEST
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        entry = manifest["files"][stage.RAW_SNAPSHOTS_FILE]
        window = {"start": entry["min"], "end": entry["max"]}
        start, end = map(_parse_utc, window.values())
        if start > end:
            raise ValueError("it ends before it starts")
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ExportError(
            f"no window of the collection in {path}: {error!r}; "
            "run `peabiru export`"
        ) from error
    return window


def _parse_utc(text: str) -> dt.datetime:
    """Reads an instant that must be written in UTC, with a Z."""
    moment = dt.datetime.fromisoformat(text)
    if not text.endswith("Z"):
        raise ValueError(f"{text} is not in UTC")
    return moment


def read_manifest(directory: pathlib.Path) -> dict:
    """Returns the manifest of an export."""
    path = directory / MANIFEST_FILE
    return json.loads(path.read_text(encoding="utf-8"))


def _arrange(
    name: str, table: pa.Table, info: TableInfo, key: tuple[str, ...]
) -> pa.Table:
    """Checks the rows and columns of a table and sorts it."""
    if table.num_rows != info.rows:
        raise ExportError(
            f"{name} has {info.rows} rows in BigQuery but {table.num_rows} "
            "were read"
        )
    lacking = [column for column in key if column not in table.column_names]
    if lacking:
        raise ExportError(
            f"{name} has no column {', '.join(lacking)}; run `dbt build`"
        )
    others = [
        field.name
        for field in table.schema
        if field.name not in key
        and field.name not in info.geography
        and not pa.types.is_nested(field.type)
    ]
    order = [(column, "ascending", "at_start") for column in (*key, *others)]
    table = table.sort_by(order)
    # Drops what the client puts on the fields, such as the WKT extension.
    plain = pa.schema(
        [pa.field(f.name, f.type, f.nullable) for f in table.schema]
    )
    return table.cast(plain)


def _write(
    table: pa.Table, path: pathlib.Path, geography: tuple[str, ...]
) -> None:
    """Writes a table, with its geographies as GeoParquet."""
    columns = {}
    for name in geography:
        shapes = shapely.from_wkt(table[name].to_numpy(zero_copy_only=False))
        wkb = shapely.to_wkb(shapes)
        index = table.schema.get_field_index(name)
        table = table.set_column(index, name, pa.array(wkb, pa.binary()))
        kinds = {
            shapely.get_type_id(shape): shape.geom_type
            for shape in shapes
            if shape is not None
        }
        columns[name] = {
            "encoding": "WKB",
            "geometry_types": sorted(kinds.values()),
        }
    if columns:
        geo = {
            "version": _GEOPARQUET_VERSION,
            "primary_column": geography[0],
            "columns": columns,
        }
        table = table.replace_schema_metadata(
            {b"geo": json.dumps(geo, sort_keys=True).encode()}
        )
    pq.write_table(table, path, compression=_COMPRESSION)


def _sha256(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _iso(moment: dt.datetime | None) -> str:
    if moment is None:
        return ""
    return moment.astimezone(dt.UTC).isoformat().replace("+00:00", "Z")
