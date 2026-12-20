"""Puts the silver together: from an export to ``<out_dir>/<run_id>/``.

Outputs. The tables of docs/spec/SPEC-silver.md and ``quality_report.json``.
The ones with a ``geometry`` column are GeoParquet in EPSG:31983.

Steps. Predictions, split points and corridor stretches are found once. The
readings then go through the rest one part at a time (``stage``), and each one
is refused by the first reason that applies: route out of the GTFS, outside
the city, off route, impossible jump. Jumps are judged only between the
readings that are left. The direction is corrected (ADR 0018) after the
distance along route and before the trips, so that a trip starts in the right
direction. A corrected reading far from the right shape is off route too.

Routes. Only the routes with readings or predictions in the export go on, so
the metro and the trains of the GTFS are not in ``route_directions``,
``stops`` nor ``split_points``. Predictions count so that a ``stop_id`` in
``predictions.parquet`` is always in ``stops.parquet``. What tells that a
reading has a route out of the GTFS is the reference: the routes that the
split left out are in the GTFS, and their readings are valid, without distance
along route and without trip. A direction out of the GTFS does not exist: a
route has both directions there, or one, and then it is either cut in two or
left out.

Order and memory. ``readings.parquet`` and ``quarantine.parquet`` are sorted
by vehicle and time, and are too big to sort in memory. Each part is written
sorted, and since a vehicle is whole in one part, the parts are then merged a
vehicle at a time, holding one batch of each. The bytes of the outputs do not
depend on the number of parts.

Approved or rejected. Everything is written to ``<run_id>.partial``, renamed
at the end:

- To ``<run_id>`` if the quality report passed. A previous result is replaced
  only then.
- To ``<run_id>.rejected`` if a rate is above its limit, with all the outputs,
  because the quarantine is what explains the rate. A previous ``<run_id>``
  stays as it was, so a folder with the name of the run is always complete and
  approved. A later run that passes does not remove the rejected one.

The staged parts are temporary and live in the ``.partial`` folder. If
anything fails the folder is removed, and the next run removes the one of a
process that was killed.
"""

from collections.abc import Collection, Iterator
import dataclasses
import heapq
import json
import logging
import operator
import pathlib
import re
import shutil
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pyproj
import shapely

from peabiru.collector import export
from peabiru.reference import geosampa
from peabiru.reference import gtfs
from peabiru.reference import manifest
from peabiru.reference import stops
from peabiru.silver import corridors
from peabiru.silver import direction
from peabiru.silver import districts
from peabiru.silver import predictions
from peabiru.silver import progress
from peabiru.silver import quality
from peabiru.silver import settings
from peabiru.silver import split
from peabiru.silver import stage
from peabiru.silver import trips

logger = logging.getLogger(__name__)

READINGS_FILE = "readings.parquet"
QUARANTINE_FILE = "quarantine.parquet"
TRIPS_FILE = "trips.parquet"
JUMPS_FILE = "jumps.parquet"
SPLIT_POINTS_FILE = "split_points.parquet"
ROUTE_DIRECTIONS_FILE = "route_directions.parquet"
STOPS_FILE = "stops.parquet"
PREDICTIONS_FILE = "predictions.parquet"
REPORT_FILE = "quality_report.json"

_PARTIAL = ".partial"
_REJECTED = ".rejected"
_OLD = ".old"

# Rows in memory for each file being written, and for each part being read.
_ROW_GROUP_ROWS = 100_000
_MERGE_BATCH_ROWS = 20_000

_GTFS_LAYERS = (gtfs.SHAPES_FILE, gtfs.ROUTE_DIRECTIONS_FILE, stops.STOPS_FILE)
_GEOSAMPA_LAYERS = (
    geosampa.CORRIDORS_FILE,
    geosampa.DISTRICTS_FILE,
    geosampa.CITY_BOUNDARY_FILE,
)


def _geo_schema(
    fields: list[tuple[str, pa.DataType]], geometry_type: str
) -> pa.Schema:
    """Adds a GeoParquet ``geometry`` column, and its metadata, to fields.

    The metadata is in the schema, so it is there even in a file written a
    piece at a time or without rows.
    """
    geo = {
        "version": "1.0.0",
        "primary_column": "geometry",
        "columns": {
            "geometry": {
                "encoding": "WKB",
                "crs": pyproj.CRS(gtfs.TARGET_CRS).to_json_dict(),
                "geometry_types": [geometry_type],
            }
        },
    }
    return pa.schema(
        [*fields, ("geometry", pa.binary())],
        metadata={"geo": json.dumps(geo)},
    )


_TIMESTAMP = stage.SCHEMA.field("captured_at").type
_REPORTED = [
    (field.name, field.type)
    for field in stage.SCHEMA
    if field.name not in ("x", "y")
]
# The corrected direction is ``direction_id``; the API one goes next to it.
_REPORTED.insert(
    [name for name, _ in _REPORTED].index("direction_id") + 1,
    ("reported_direction_id", stage.SCHEMA.field("direction_id").type),
)

READINGS_SCHEMA = _geo_schema(
    [
        *_REPORTED,
        ("trip_id", pa.string()),
        ("distance_along_m", pa.float64()),
        ("corridor_id", pa.int64()),
        ("district_id", pa.string()),
        ("subprefecture_id", pa.int64()),
    ],
    "Point",
)
"""Columns of the valid readings."""

QUARANTINE_SCHEMA = _geo_schema(
    [
        *_REPORTED,
        ("reason", pa.string()),
        ("distance_outside_city_m", pa.float64()),
        ("distance_from_shape_m", pa.float64()),
    ],
    "Point",
)
"""Columns of the refused readings.

The distances are null when an earlier reason applied before measuring them.
"""

TRIPS_SCHEMA = pa.schema(
    [
        ("trip_id", pa.string()),
        ("vehicle_id", pa.string()),
        ("route_id", pa.string()),
        ("direction_id", pa.int64()),
        ("started_at", _TIMESTAMP),
        ("ended_at", _TIMESTAMP),
        ("from_m", pa.float64()),
        ("to_m", pa.float64()),
        ("reading_count", pa.int64()),
        ("is_complete", pa.bool_()),
        ("start_reason", pa.string()),
        ("is_direction_corrected", pa.bool_()),
    ]
)
"""Columns of the trips."""

JUMPS_SCHEMA = pa.schema(
    [
        ("vehicle_id", pa.string()),
        ("before_reading_id", pa.string()),
        ("after_reading_id", pa.string()),
        ("before_captured_at", _TIMESTAMP),
        ("after_captured_at", _TIMESTAMP),
        ("distance_m", pa.float64()),
        ("speed_kmh", pa.float64()),
        ("action", pa.string()),
    ]
)
"""Columns of the jumps."""

SPLIT_POINTS_SCHEMA = _geo_schema(
    [
        ("route_id", pa.string()),
        ("shape_id", pa.string()),
        ("readings_0", pa.int64()),
        ("readings_1", pa.int64()),
        ("split_m", pa.float64()),
        ("slack_m", pa.float64()),
        ("fit", pa.float64()),
        ("excluded_reason", pa.string()),
    ],
    "Point",
)
"""Columns of the split points. No geometry where no cut was found."""

ROUTE_DIRECTIONS_SCHEMA = _geo_schema(
    [
        ("route_id", pa.string()),
        ("direction_id", pa.int64()),
        ("shape_id", pa.string()),
        ("length_m", pa.float64()),
    ],
    "LineString",
)
"""Columns of the route directions, with the halves."""

STOPS_SCHEMA = _geo_schema(
    [
        ("route_id", pa.string()),
        ("direction_id", pa.int64()),
        ("stop_sequence", pa.int64()),
        ("stop_id", pa.string()),
        ("stop_name", pa.string()),
        ("distance_along_m", pa.float64()),
        ("distance_from_shape_m", pa.float64()),
    ],
    "Point",
)
"""Columns of the stops, relative to the halves."""

PREDICTIONS_SCHEMA = pa.schema(
    [
        *predictions.SCHEMA,
        pa.field("stop_id", pa.string()),
        pa.field("stop_match", pa.string()),
    ]
)
"""Columns of the predictions."""


class BuildError(ValueError):
    """The silver cannot be built from these inputs."""


@dataclasses.dataclass(frozen=True)
class BuildResult:
    """What ``build`` wrote.

    Attributes:
        directory: Where the outputs are: ``<run_id>``, or
            ``<run_id>.rejected`` if the report did not pass.
        report: The quality report.
    """

    directory: pathlib.Path
    report: dict[str, Any]


@dataclasses.dataclass(frozen=True)
class _Network:
    """What the readings of every part are compared to."""

    gtfs_routes: frozenset[str]
    split: split.SplitResult
    stretches: pd.DataFrame
    districts: gpd.GeoDataFrame
    boundary: gpd.GeoDataFrame


def build(
    export_dir: pathlib.Path,
    reference_dir: pathlib.Path,
    out_dir: pathlib.Path,
    *,
    parts: int = settings.STAGE_PARTS,
) -> BuildResult:
    """Writes the silver of one collection run.

    Args:
        export_dir: An export directory, the one with ``manifest.json``.
        reference_dir: Where the ``peabiru reference`` commands wrote.
        out_dir: Where to create the folder of the run.
        parts: How many parts to divide the readings into. It only changes
            the memory needed.

    Returns:
        Where the outputs are and the quality report, which may not have
        passed.

    Raises:
        BuildError: If the run id is not a folder name, a reference layer is
            missing or has no usable corridor, or there are no readings.
        stage.StageError: If the export or the GTFS layers cannot be trusted.
        OSError: If reading or writing fails.

        For any of them, a previous result stays as it was.
    """
    run_id = _read_run_id(export_dir)
    _check_layers(reference_dir)
    stage.check_export(export_dir)
    stage.check_reference(export_dir, reference_dir)

    approved = out_dir / run_id
    rejected = out_dir / f"{run_id}{_REJECTED}"
    partial = out_dir / f"{run_id}{_PARTIAL}"
    for directory in (approved, rejected):
        _recover(directory)
    if partial.exists():
        shutil.rmtree(partial)
    try:
        partial.mkdir(parents=True)
        report = _write_outputs(
            export_dir, reference_dir, partial, run_id, parts
        )
        directory = approved if report["passed"] else rejected
        _replace(partial, directory)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    return BuildResult(directory=directory, report=report)


def _read_run_id(export_dir: pathlib.Path) -> str:
    """Reads the collection run id, making sure it is a plain folder name."""
    path = export_dir / export.MANIFEST
    if not path.is_file():
        raise stage.StageError(f"{export_dir} is not an export: no {path.name}")
    try:
        run_id = json.loads(path.read_text(encoding="utf-8")).get(
            "collection_run_id"
        )
    except (json.JSONDecodeError, AttributeError) as error:
        raise BuildError(
            f"{path} is not an export manifest: {error}"
        ) from error
    if (
        not isinstance(run_id, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", run_id)
        or run_id.endswith((_PARTIAL, _REJECTED, _OLD))
    ):
        raise BuildError(
            f"the collection run id in {path} cannot name a folder: {run_id!r}"
        )
    return run_id


def _check_layers(reference_dir: pathlib.Path) -> None:
    """Checks that every layer is there, with its origin in the manifest."""
    known = manifest.read(reference_dir / manifest.FILE_NAME)
    for command, names in (
        ("gtfs", _GTFS_LAYERS),
        ("geosampa", _GEOSAMPA_LAYERS),
    ):
        missing = [
            name
            for name in names
            if name not in known or not (reference_dir / name).is_file()
        ]
        if missing:
            raise BuildError(
                f"{reference_dir} has no {', '.join(missing)}; "
                f"run `peabiru reference {command}`"
            )
    try:
        corridors.usable_corridors(
            gpd.read_parquet(reference_dir / geosampa.CORRIDORS_FILE)
        )
    except ValueError as error:
        raise BuildError(str(error)) from error


def _recover(directory: pathlib.Path) -> None:
    """Finishes what a run killed inside ``_replace`` left behind."""
    old = directory.with_name(directory.name + _OLD)
    if old.exists():
        if directory.exists():
            shutil.rmtree(old)
        else:
            old.rename(directory)


def _replace(partial: pathlib.Path, directory: pathlib.Path) -> None:
    """Renames ``partial`` to ``directory``, which may exist already."""
    old = directory.with_name(directory.name + _OLD)
    if directory.exists():
        directory.rename(old)
    try:
        partial.rename(directory)
    except BaseException:
        if old.exists():
            old.rename(directory)
        raise
    # The new one is in place. If this fails, the next run does it.
    shutil.rmtree(old, ignore_errors=True)


def _write_outputs(
    export_dir: pathlib.Path,
    reference_dir: pathlib.Path,
    out_dir: pathlib.Path,
    run_id: str,
    parts: int,
) -> dict[str, Any]:
    """Writes every output to ``out_dir`` and returns the quality report."""
    work_dir = out_dir / "work"
    staged = stage.stage_readings(export_dir, work_dir / "staged", parts=parts)
    if not staged.readings:
        raise BuildError(f"{export_dir} has no readings")
    logger.info("staged %d readings", staged.readings)

    network, matches = _prepare_network(
        export_dir, reference_dir, staged.directory, out_dir
    )
    logger.info(
        "prepared %d route directions", len(network.split.route_directions)
    )

    counts = quality.ReadingCounts()
    written: dict[str, list[pathlib.Path]] = {
        READINGS_FILE: [],
        QUARANTINE_FILE: [],
    }
    found: dict[str, list[pa.Table]] = {TRIPS_FILE: [], JUMPS_FILE: []}
    for path in stage.part_paths(staged.directory):
        tables = _process_part(path, network, run_id, counts)
        # Not needed again, and the disk has to hold the results too.
        path.unlink()
        for name, paths in written.items():
            paths.append(work_dir / f"{path.stem}-{name}")
            pq.write_table(
                tables[name], paths[-1], row_group_size=_MERGE_BATCH_ROWS
            )
        for name, pieces in found.items():
            pieces.append(tables[name])
        logger.info("processed %s", path.stem)
    if counts.total != staged.readings:
        raise RuntimeError(
            f"{staged.readings} readings went in and {counts.total} came out"
        )

    _merge_parts(written[READINGS_FILE], out_dir / READINGS_FILE)
    _merge_parts(written[QUARANTINE_FILE], out_dir / QUARANTINE_FILE)
    shutil.rmtree(work_dir)
    trip_table = pa.concat_tables(found[TRIPS_FILE]).sort_by(
        [(key, "ascending") for key in ("vehicle_id", "started_at", "trip_id")]
    )
    _write(out_dir / TRIPS_FILE, trip_table)
    jump_table = pa.concat_tables(found[JUMPS_FILE]).sort_by(
        [
            (key, "ascending")
            for key in ("vehicle_id", "after_captured_at", "after_reading_id")
        ]
    )
    _write(out_dir / JUMPS_FILE, jump_table)

    report = quality.build_report(
        run_id,
        stage.collection_date(export_dir).isoformat(),
        counts,
        quality.Tables(
            split_points=network.split.split_points,
            trips=trip_table.to_pandas(),
            jumps=jump_table.to_pandas(),
        ),
        matches,
    )
    (out_dir / REPORT_FILE).write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return report


def _prepare_network(
    export_dir: pathlib.Path,
    reference_dir: pathlib.Path,
    staged_dir: pathlib.Path,
    out_dir: pathlib.Path,
) -> tuple[_Network, dict[str, int]]:
    """Writes the outputs that do not depend on the parts.

    Returns:
        What the readings are compared to, and the count of the predictions
        by ``stop_match``.
    """
    route_directions = pd.read_parquet(
        reference_dir / gtfs.ROUTE_DIRECTIONS_FILE
    )
    reference_stops = gpd.read_parquet(reference_dir / stops.STOPS_FILE)
    predicted = predictions.read_predictions(export_dir)

    in_use = _staged_routes(staged_dir) | set(predicted["route_id"])
    used = route_directions[route_directions["route_id"].isin(in_use)]
    result = split.split_routes(
        stage.read_routes(staged_dir, split.single_direction_routes(used)),
        gpd.read_parquet(reference_dir / gtfs.SHAPES_FILE),
        used,
        reference_stops[reference_stops["route_id"].isin(in_use)],
    )
    for name, frame, schema in (
        (SPLIT_POINTS_FILE, result.split_points, SPLIT_POINTS_SCHEMA),
        (
            ROUTE_DIRECTIONS_FILE,
            result.route_directions,
            ROUTE_DIRECTIONS_SCHEMA,
        ),
        (STOPS_FILE, result.stops, STOPS_SCHEMA),
    ):
        _write(
            out_dir / name,
            _to_table(frame, schema, frame.geometry.to_numpy()),
        )

    predicted = predictions.match_stops(
        predicted, result.stops, reference_stops
    )
    _write(out_dir / PREDICTIONS_FILE, _to_table(predicted, PREDICTIONS_SCHEMA))

    network = _Network(
        gtfs_routes=frozenset(route_directions["route_id"]),
        split=result,
        stretches=corridors.find_stretches(
            result.route_directions,
            gpd.read_parquet(reference_dir / geosampa.CORRIDORS_FILE),
        ),
        districts=gpd.read_parquet(reference_dir / geosampa.DISTRICTS_FILE),
        boundary=gpd.read_parquet(reference_dir / geosampa.CITY_BOUNDARY_FILE),
    )
    return network, predictions.count_matches(predicted)


def _staged_routes(staged_dir: pathlib.Path) -> set[str]:
    """Every route with a reading."""
    routes: set[str] = set()
    for path in stage.part_paths(staged_dir):
        column = pq.read_table(path, columns=["route_id"])["route_id"]
        routes.update(pc.unique(column).to_pylist())
    return routes


def _process_part(
    path: pathlib.Path,
    network: _Network,
    run_id: str,
    counts: quality.ReadingCounts,
) -> dict[str, pa.Table]:
    """Takes the readings of some vehicles through every step.

    Args:
        path: One of the staged parts.
        network: What to compare them to.
        run_id: The collection run.
        counts: Where to add what the report needs.

    Returns:
        The pieces of the readings, the quarantine, the trips and the jumps,
        by output file. The first two are sorted.
    """
    refused: list[pa.Table] = []
    refused_counts: dict[str, int] = {}

    def refuse(
        readings: pd.DataFrame, is_bad: pd.Series, reason: str
    ) -> pd.DataFrame:
        bad = readings[is_bad].assign(reason=reason)
        refused.append(_to_table(bad, QUARANTINE_SCHEMA, _points(bad)))
        refused_counts[reason] = refused_counts.get(reason, 0) + len(bad)
        return readings[~is_bad]

    readings = stage.read_part(path)
    readings = readings.assign(reported_direction_id=readings["direction_id"])
    readings = refuse(
        readings,
        ~readings["route_id"].isin(network.gtfs_routes),
        quality.ROUTE_NOT_IN_GTFS,
    )
    readings = districts.assign_districts(
        readings, network.districts, network.boundary
    )
    readings = refuse(
        readings, districts.is_outside_city(readings), quality.OUTSIDE_CITY
    )
    route_directions = network.split.route_directions
    readings = progress.locate_readings(readings, route_directions)
    readings = refuse(
        readings,
        readings["distance_from_shape_m"] > settings.OFF_ROUTE_M,
        quality.OFF_ROUTE,
    )
    corrected = direction.correct_directions(readings, route_directions)
    counts.add_corrections(corrected.readings, corrected.stretches)
    readings = refuse(
        corrected.readings,
        corrected.readings["distance_from_shape_m"] > settings.OFF_ROUTE_M,
        quality.OFF_ROUTE,
    )
    result = trips.build_trips(readings, route_directions, run_id)
    readings = refuse(
        result.readings,
        result.readings["is_undone_jump"],
        quality.IMPOSSIBLE_JUMP,
    )
    readings = corridors.assign_corridors(readings, network.stretches)

    split_points = network.split.split_points
    excluded = split_points.dropna(subset="excluded_reason")
    counts.add(
        readings,
        refused_counts,
        dict(
            zip(excluded["route_id"], excluded["excluded_reason"], strict=True)
        ),
    )
    return {
        READINGS_FILE: _to_table(readings, READINGS_SCHEMA, _points(readings)),
        QUARANTINE_FILE: pa.concat_tables(refused).sort_by(stage._SORT_KEYS),
        TRIPS_FILE: _to_table(result.trips, TRIPS_SCHEMA),
        JUMPS_FILE: _to_table(result.jumps, JUMPS_SCHEMA),
    }


def _points(readings: pd.DataFrame) -> np.ndarray:
    """The position of each reading, None if it could not be projected."""
    xy = readings[["x", "y"]].to_numpy()
    points = np.full(len(xy), None, dtype=object)
    projected = np.isfinite(xy).all(axis=1)
    points[projected] = shapely.points(xy[projected])
    return points


def _to_table(
    frame: pd.DataFrame, schema: pa.Schema, geometry: np.ndarray | None = None
) -> pa.Table:
    """Gives a frame the columns of a schema; the ones it lacks are null."""
    columns = [name for name in schema.names if name != "geometry"]
    table = pa.Table.from_pandas(
        pd.DataFrame(frame).reindex(columns=columns),
        schema=pa.schema([schema.field(name) for name in columns]),
        preserve_index=False,
    )
    if geometry is not None:
        wkb = pa.array(shapely.to_wkb(geometry), pa.binary())
        table = table.append_column("geometry", wkb)
    return table.replace_schema_metadata(schema.metadata)


def _write(path: pathlib.Path, table: pa.Table) -> None:
    """Writes a table, with bytes that depend only on its content."""
    pq.write_table(table.combine_chunks(), path, row_group_size=_ROW_GROUP_ROWS)


def _merge_parts(
    paths: Collection[pathlib.Path], out_path: pathlib.Path
) -> None:
    """Merges files sorted by vehicle, each vehicle in a single file."""
    runs = heapq.merge(
        *(_vehicle_runs(path) for path in paths), key=operator.itemgetter(0)
    )
    schema = pq.read_schema(next(iter(paths)))
    with pq.ParquetWriter(out_path, schema) as writer:
        # The rows of a group do not depend on how the parts were divided.
        for table in stage._rebatch(
            (batch for _, batch in runs), _ROW_GROUP_ROWS
        ):
            writer.write_table(table.combine_chunks())


def _vehicle_runs(path: pathlib.Path) -> Iterator[tuple[str, pa.RecordBatch]]:
    """Streams a file sorted by vehicle, with one vehicle in each batch."""
    with pq.ParquetFile(path) as file:
        for batch in file.iter_batches(batch_size=_MERGE_BATCH_ROWS):
            runs = pc.run_end_encode(batch.column("vehicle_id"))
            start = 0
            for vehicle_id, end in zip(
                runs.values.to_pylist(), runs.run_ends.to_pylist(), strict=True
            ):
                yield vehicle_id, batch.slice(start, end - start)
                start = end
