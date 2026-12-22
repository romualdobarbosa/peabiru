"""Loads the silver of a collection run into BigQuery.

Two steps, so that nothing is sent before every check has passed. ``prepare``
reads the silver and writes one Parquet file per table, with the columns that
go to the cloud and an estimate of their size there. ``send`` uploads them.
In between, ``check_size`` refuses a load that is too big. The sandbox gives
10 GiB for the whole life of the project and deleting gives nothing back, so
every load counts, even one that replaces another.

Tables. The contract is in docs/planos/plano-gold.md and in ``SCHEMAS``. Each
collection run has its own dataset, ``peabiru_<run_id>``.

- ``trip_key`` stands for the 49 characters of ``trip_id``. It is the position,
  from 1, of the ``trip_id`` among all the ones of the collection run in
  order, whatever the routes loaded.
- ``src_route_directions`` has each shape twice. ``geography`` is for spatial
  functions, and BigQuery may change its vertices. ``shape_lons``,
  ``shape_lats`` and ``shape_distances_m`` are arrays with the exact vertices
  of the silver, in order. The distance is measured in the metric CRS of the
  silver, on the same scale as ``distance_along_m``: it goes from 0 to
  ``length_m``. The halves of a split route each start at 0.
- ``headsign`` is the one the GTFS gives to the route direction. The return
  half of a split route has none there, and gets the rest of the name of the
  route: "Cptm Perus - Morro Doce" goes to "Morro Doce" and comes back to
  "Cptm Perus". Where the name does not settle it (``return_headsign``), it is
  null instead of a guess.
- ``src_scheduled_headways`` has the hour of the day, from 0 to 23, instead of
  the time band. The GTFS describes the round trip of a split route as one
  direction, so both halves get its headways (ADR 0017).
- ``src_corridors`` has the corridors a reading can have, with any ``routes``.
  GeoSampa splits some corridors into features with their own names, such as
  "... - TRECHO RUDGE". The shortest one is the name of the whole corridor.
  ``geography`` is a multi-line with every feature, not simplified. BigQuery
  may change its vertices, which is fine for a thin line on a map.
- ``src_predictions`` keeps the predictions whose stop did not match, with a
  null ``stop_id``, so that none disappears without being counted.

Geometries go as WKB in WGS 84, longitude first, and the schema of the load
job turns them into ``GEOGRAPHY``.

Estimate. The logical size of each type in BigQuery: 8 bytes for numbers and
timestamps, 1 for booleans, 2 plus the UTF-8 bytes for strings, 16 plus 24 per
vertex for geographies, the sum of the elements for arrays, and nothing for
nulls.
https://cloud.google.com/bigquery/docs/reference/standard-sql/data-types#data_type_sizes
BigQuery adds or drops a few vertices where a line crosses or retraces itself,
and may store it as a multi-line, so lines can differ from the estimate.

Replacing. Each table is replaced as a whole when its load job ends. The seven
jobs are not one transaction: if one fails, the dataset has tables of two
loads, and the error says which were replaced. Replacing a table does not renew
the 60 days that the sandbox gives it, counted from its first load.
"""

from collections.abc import Collection, Iterable, Iterator
import dataclasses
import json
import pathlib
import re
from typing import Any

import geopandas as gpd
from google.api_core import exceptions as api_exceptions
from google.auth import exceptions as auth_exceptions
from google.cloud import bigquery
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import shapely

from peabiru.reference import geosampa
from peabiru.reference import gtfs
from peabiru.reference import headways
from peabiru.reference import manifest
from peabiru.silver import build
from peabiru.silver import corridors

LOCATION = "US"
"""Where the datasets are, the default region of the sandbox."""

BYTES_PER_GB = 10**9

SCHEMAS = {
    "src_readings": {
        "trip_key": "INTEGER",
        "captured_at": "TIMESTAMP",
        "distance_along_m": "FLOAT",
        "corridor_id": "INTEGER",
        "lon": "FLOAT",
        "lat": "FLOAT",
    },
    "src_trips": {
        "trip_key": "INTEGER",
        "vehicle_id": "STRING",
        "route_id": "STRING",
        "direction_id": "INTEGER",
        "started_at": "TIMESTAMP",
        "ended_at": "TIMESTAMP",
        "is_complete": "BOOLEAN",
        "start_reason": "STRING",
    },
    "src_stops": {
        "route_id": "STRING",
        "direction_id": "INTEGER",
        "stop_sequence": "INTEGER",
        "stop_id": "STRING",
        "stop_name": "STRING",
        "distance_along_m": "FLOAT",
        "geography": "GEOGRAPHY",
    },
    "src_route_directions": {
        "route_id": "STRING",
        "direction_id": "INTEGER",
        "length_m": "FLOAT",
        "is_split": "BOOLEAN",
        "headsign": "STRING",
        "shape_lons": "REPEATED FLOAT",
        "shape_lats": "REPEATED FLOAT",
        "shape_distances_m": "REPEATED FLOAT",
        "geography": "GEOGRAPHY",
    },
    "src_scheduled_headways": {
        "route_id": "STRING",
        "direction_id": "INTEGER",
        "hour": "INTEGER",
        "headway_secs": "INTEGER",
    },
    "src_corridors": {
        "corridor_id": "INTEGER",
        "name": "STRING",
        "geography": "GEOGRAPHY",
    },
    "src_predictions": {
        "vehicle_id": "STRING",
        "route_id": "STRING",
        "direction_id": "INTEGER",
        "stop_id": "STRING",
        "queried_at": "TIMESTAMP",
        "arrival_at": "TIMESTAMP",
    },
}
"""The columns of each table, with their BigQuery types.

``REPEATED FLOAT`` is an array of numbers.
"""

_ARROW_TYPES = {
    "INTEGER": pa.int64(),
    "FLOAT": pa.float64(),
    "TIMESTAMP": pa.timestamp("ms", tz="UTC"),
    "BOOLEAN": pa.bool_(),
    "STRING": pa.string(),
    "GEOGRAPHY": pa.binary(),
    "REPEATED FLOAT": pa.list_(pa.float64()),
}
_FIXED_BYTES = {"INTEGER": 8, "FLOAT": 8, "TIMESTAMP": 8, "BOOLEAN": 1}
_REPEATED = "REPEATED "
_STRING_BYTES = 2
_GEOGRAPHY_BYTES = 16
_VERTEX_BYTES = 24

_WGS84 = "EPSG:4326"

# Between the two ends of a route in its name, as in "Cptm Perus - Morro Doce".
# A hyphen without spaces belongs to the name of a place.
_NAME_SEPARATOR = " - "
_RETURN_DIRECTION = 1
_HOURS_PER_DAY = 24

# Readings in memory at a time.
_BATCH_ROWS = 500_000

_INPUTS = {
    build.READINGS_FILE: build.READINGS_SCHEMA,
    build.TRIPS_FILE: build.TRIPS_SCHEMA,
    build.STOPS_FILE: build.STOPS_SCHEMA,
    build.ROUTE_DIRECTIONS_FILE: build.ROUTE_DIRECTIONS_SCHEMA,
    build.SPLIT_POINTS_FILE: build.SPLIT_POINTS_SCHEMA,
    build.PREDICTIONS_FILE: build.PREDICTIONS_SCHEMA,
}

# Where the quality report has the number of rows of a file.
_REPORTED_ROWS = {
    build.READINGS_FILE: ("readings", "valid"),
    build.TRIPS_FILE: ("trips", "total"),
    build.PREDICTIONS_FILE: ("predictions", "total"),
}


class LoadError(ValueError):
    """The silver cannot be loaded."""


@dataclasses.dataclass(frozen=True)
class PreparedTable:
    """A table ready to be sent.

    Attributes:
        name: Its name in the dataset.
        path: The Parquet file.
        rows: How many rows it has.
        estimated_bytes: The size it should have in BigQuery.
    """

    name: str
    path: pathlib.Path
    rows: int
    estimated_bytes: int


@dataclasses.dataclass(frozen=True)
class Prepared:
    """What ``prepare`` wrote.

    Attributes:
        dataset: The dataset of the collection run.
        tables: The tables, in the order of ``SCHEMAS``.
    """

    dataset: str
    tables: list[PreparedTable]

    @property
    def estimated_bytes(self) -> int:
        """The size of all the tables together."""
        return sum(table.estimated_bytes for table in self.tables)


@dataclasses.dataclass(frozen=True)
class LoadedTable:
    """A table as BigQuery describes it after the load."""

    name: str
    rows: int
    size_bytes: int


def prepare(
    silver_dir: pathlib.Path,
    reference_dir: pathlib.Path,
    work_dir: pathlib.Path,
    *,
    routes: Collection[str] | None = None,
) -> Prepared:
    """Writes the tables of the contract to local Parquet files.

    Args:
        silver_dir: The folder of a collection run, as ``peabiru silver``
            wrote it.
        reference_dir: Where the ``peabiru reference`` commands wrote.
        work_dir: An existing directory for the files.
        routes: Which routes to load; all of them if None.

    Returns:
        The files, with their estimated sizes.

    Raises:
        LoadError: If the silver is rejected or incomplete, the reference does
            not go with it, or a route has nothing to load.
        OSError: If reading or writing fails.
    """
    if routes is not None and not routes:
        raise LoadError("the list of routes is empty")
    try:
        report = _check_silver(silver_dir)
        _check_reference(reference_dir, report["gtfs_date"])
        dataset = dataset_name(report["collection_run_id"])
        route_directions = gpd.read_parquet(
            silver_dir / build.ROUTE_DIRECTIONS_FILE
        )
        split_points = pd.read_parquet(
            silver_dir / build.SPLIT_POINTS_FILE,
            columns=["route_id", "excluded_reason"],
        )
        if routes is not None:
            _check_routes(routes, route_directions, split_points)
        trip_ids = _ordered_trip_ids(silver_dir)

        def read(name: str) -> pa.Table:
            return _only(pq.read_table(silver_dir / name), routes)

        is_cut = split_points["excluded_reason"].isna()
        route_directions["is_split"] = route_directions["route_id"].isin(
            split_points.loc[is_cut, "route_id"]
        )
        if routes is not None:
            route_directions = route_directions[
                route_directions["route_id"].isin(routes)
            ]
        route_directions = _with_headsign(route_directions, reference_dir)
        stops = gpd.read_parquet(silver_dir / build.STOPS_FILE)
        if routes is not None:
            stops = stops[stops["route_id"].isin(routes)]
        contents: dict[str, Iterable[pa.Table]] = {
            "src_readings": _readings(silver_dir, trip_ids, routes),
            "src_trips": [_with_trip_key(read(build.TRIPS_FILE), trip_ids)],
            "src_stops": [_with_geography(stops)],
            "src_route_directions": [
                _with_shape_arrays(
                    _with_geography(route_directions), route_directions
                )
            ],
            "src_scheduled_headways": [
                pa.Table.from_pandas(
                    schedule_by_hour(
                        pd.read_parquet(
                            reference_dir / headways.SCHEDULED_HEADWAYS_FILE
                        ),
                        route_directions,
                    ),
                    preserve_index=False,
                )
            ],
            "src_corridors": [
                _corridors(
                    gpd.read_parquet(reference_dir / geosampa.CORRIDORS_FILE)
                )
            ],
            "src_predictions": [read(build.PREDICTIONS_FILE)],
        }
        tables = [
            _write(name, contents[name], work_dir / f"{name}.parquet")
            for name in SCHEMAS
        ]
    except pa.ArrowException as error:
        raise LoadError(f"cannot read the inputs: {error}") from error
    return Prepared(dataset=dataset, tables=tables)


def check_size(prepared: Prepared, max_gb: float) -> None:
    """Refuses a load above the limit.

    Args:
        prepared: What ``prepare`` returned.
        max_gb: The limit, in GB of 10^9 bytes.

    Raises:
        LoadError: If the estimate is above it.
    """
    if prepared.estimated_bytes > max_gb * BYTES_PER_GB:
        raise LoadError(
            f"the load is estimated at "
            f"{prepared.estimated_bytes / BYTES_PER_GB:.3f} GB, above "
            f"LOAD_MAX_GB ({max_gb:g}); nothing was sent"
        )


def send(prepared: Prepared, project: str) -> list[LoadedTable]:
    """Uploads the tables, replacing the ones of a previous load.

    Args:
        prepared: What ``prepare`` returned.
        project: The id of the Google Cloud project.

    Returns:
        The tables as they are in BigQuery.

    Raises:
        LoadError: If BigQuery cannot be reached, refuses a table, or ends up
            with another number of rows.
    """
    loaded: list[LoadedTable] = []
    try:
        with bigquery.Client(project=project, location=LOCATION) as client:
            client.create_dataset(prepared.dataset, exists_ok=True)
            for table in prepared.tables:
                loaded.append(_send_table(client, prepared.dataset, table))
    except (
        api_exceptions.GoogleAPIError,
        auth_exceptions.GoogleAuthError,
        LoadError,
        OSError,
    ) as error:
        replaced = ", ".join(table.name for table in loaded) or "none"
        raise LoadError(
            f"the load into {prepared.dataset} stopped: {error} "
            f"(tables replaced before that: {replaced})"
        ) from error
    return loaded


def dataset_name(run_id: str) -> str:
    """Returns the dataset of a collection run.

    Args:
        run_id: The collection run id.

    Returns:
        ``peabiru_<run_id>``, with ``_`` instead of ``-``.

    Raises:
        LoadError: If the id has a character that a dataset cannot have.
    """
    name = f"peabiru_{run_id.replace('-', '_')}"
    if not re.fullmatch(r"[A-Za-z0-9_]+", name):
        raise LoadError(f"the run id {run_id!r} cannot name a dataset")
    return name


def schedule_by_hour(
    scheduled_headways: pd.DataFrame, route_directions: pd.DataFrame
) -> pd.DataFrame:
    """Gives each route direction its scheduled headway by hour of the day.

    Args:
        scheduled_headways: The reference layer, by time band.
        route_directions: ``route_id``, ``direction_id`` and ``is_split`` of
            the route directions wanted.

    Returns:
        ``route_id``, ``direction_id``, ``hour`` and ``headway_secs``, sorted.
        Both halves of a split route have the headways of the round trip.

    Raises:
        LoadError: If a band is not inside one hour of the day, or an hour has
            two bands.
    """
    keys = ["route_id", "direction_id"]
    wanted = pd.DataFrame(route_directions[[*keys, "is_split"]])
    halves = wanted[wanted["is_split"]].merge(
        scheduled_headways.drop(columns="direction_id"), on="route_id"
    )
    whole = wanted[~wanted["is_split"]].merge(scheduled_headways, on=keys)
    bands = pd.concat([whole, halves], ignore_index=True)
    bands["hour"] = bands["start_secs"] // 3600
    is_outside = (
        ~bands["hour"].between(0, _HOURS_PER_DAY - 1)
        # The end may be the last minute of the hour or the next hour sharp.
        | (bands["end_secs"] > (bands["hour"] + 1) * 3600)
    )
    for is_bad, problem in (
        (is_outside, "a band that is not inside one hour of the day"),
        (bands.duplicated([*keys, "hour"]), "two bands in the same hour"),
    ):
        if is_bad.any():
            names = sorted(set(bands.loc[is_bad, "route_id"]))
            raise LoadError(
                f"the scheduled headways have {problem}: {', '.join(names)}"
            )
    return bands.sort_values([*keys, "hour"], ignore_index=True)[
        [*keys, "hour", "headway_secs"]
    ]


def corridor_names(layer: gpd.GeoDataFrame) -> pd.DataFrame:
    """Returns the corridors a reading can have, with one name each.

    Args:
        layer: The ``corridors.parquet`` layer.

    Returns:
        ``corridor_id`` and ``name``, sorted.

    Raises:
        LoadError: If the layer has no corridor that counts.
    """
    try:
        usable = corridors.usable_corridors(layer)
    except ValueError as error:
        raise LoadError(str(error)) from error
    names = pd.DataFrame(
        {
            "corridor_id": usable[corridors.CORRIDOR_CODE],
            "name": usable["nm_corredor"],
        }
    )
    names["length"] = names["name"].str.len()
    return (
        names.sort_values(["corridor_id", "length", "name"])
        .drop_duplicates("corridor_id")
        .drop(columns="length")
        .reset_index(drop=True)
    )


def return_headsign(
    route_long_name: str | None, outbound_headsign: str | None
) -> str | None:
    """Finds where a route comes back to, in its name.

    Args:
        route_long_name: The name in ``routes.txt``, such as
            "Cptm Perus - Morro Doce".
        outbound_headsign: The destination of the other direction, such as
            "Morro Doce".

    Returns:
        What is left of the name without the outbound headsign, which must be
        its beginning or its end, apart from the rest by " - ". Either may have
        a " - " of its own: "Pq. Continental - Metrô - Trianon - Masp" with
        "Metrô - Trianon - Masp" gives "Pq. Continental". None if the outbound
        headsign is at neither end, if nothing is left, or if it is at both
        ends and they leave different names. The spaces around each " - " and
        at the ends are ignored.
    """
    if pd.isna(route_long_name) or pd.isna(outbound_headsign):
        return None
    sides = [side.strip() for side in route_long_name.split(_NAME_SEPARATOR)]
    outbound = [
        side.strip() for side in outbound_headsign.split(_NAME_SEPARATOR)
    ]
    size = len(outbound)
    rests = set()
    if sides[:size] == outbound:
        rests.add(_NAME_SEPARATOR.join(sides[size:]))
    if sides[-size:] == outbound:
        rests.add(_NAME_SEPARATOR.join(sides[:-size]))
    if len(rests) != 1:
        return None
    return rests.pop() or None


def _corridors(layer: gpd.GeoDataFrame) -> pa.Table:
    """One row per corridor, with its name and all its features in one shape."""
    names = corridor_names(layer)
    usable = corridors.usable_corridors(layer)
    lines = usable.geometry.groupby(usable[corridors.CORRIDOR_CODE]).agg(
        lambda parts: shapely.multilinestrings(
            shapely.get_parts(parts.to_numpy())
        )
    )
    return _with_geography(
        gpd.GeoDataFrame(
            names,
            geometry=lines.loc[names["corridor_id"]].to_numpy(),
            crs=layer.crs,
        )
    )


def _check_silver(silver_dir: pathlib.Path) -> dict[str, Any]:
    """Checks that a silver is approved and whole, and returns its report."""
    name = silver_dir.resolve().name
    for suffix in (build._REJECTED, build._PARTIAL, build._OLD):
        if name.endswith(suffix):
            raise LoadError(f"{silver_dir} is not an approved silver: {suffix}")
    missing = [
        file
        for file in (*_INPUTS, build.REPORT_FILE)
        if not (silver_dir / file).is_file()
    ]
    if missing:
        raise LoadError(
            f"{silver_dir} is incomplete: no {', '.join(missing)}; "
            "run `peabiru silver` again"
        )
    path = silver_dir / build.REPORT_FILE
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
        is_approved = report["passed"] is True
        expected_rows = {
            file: report[section][key]
            for file, (section, key) in _REPORTED_ROWS.items()
        }
        for key in ("collection_run_id", "gtfs_date"):
            if not isinstance(report[key], str):
                raise TypeError(f"{key} is not a text")
    except (ValueError, KeyError, TypeError) as error:
        raise LoadError(f"{path} is not a quality report: {error!r}") from error
    if not is_approved:
        raise LoadError(f"{silver_dir} was rejected by its quality report")
    for file, schema in _INPUTS.items():
        metadata = pq.read_metadata(silver_dir / file)
        lacking = set(schema.names) - set(
            metadata.schema.to_arrow_schema().names
        )
        if lacking:
            raise LoadError(
                f"{silver_dir / file} has no column "
                f"{', '.join(sorted(lacking))}; run `peabiru silver` again"
            )
        rows = expected_rows.get(file, metadata.num_rows)
        if metadata.num_rows != rows:
            raise LoadError(
                f"{silver_dir / file} has {metadata.num_rows} rows and the "
                f"quality report says {rows}; run `peabiru silver` again"
            )
    return report


def _check_reference(reference_dir: pathlib.Path, gtfs_date: str) -> None:
    """Checks that the layers are there, with the GTFS of the silver."""
    known = manifest.read(reference_dir / manifest.FILE_NAME)
    for command, name in (
        ("gtfs", headways.SCHEDULED_HEADWAYS_FILE),
        ("gtfs", gtfs.ROUTE_DIRECTIONS_FILE),
        ("geosampa", geosampa.CORRIDORS_FILE),
    ):
        if name not in known or not (reference_dir / name).is_file():
            raise LoadError(
                f"{reference_dir} has no {name}; "
                f"run `peabiru reference {command}`"
            )
    for name in (headways.SCHEDULED_HEADWAYS_FILE, gtfs.ROUTE_DIRECTIONS_FILE):
        date = known[name]["date"]
        if date != gtfs_date:
            raise LoadError(
                f"the silver used the GTFS of {gtfs_date}, but "
                f"{reference_dir / name} is of {date}"
            )
    path = reference_dir / gtfs.ROUTE_DIRECTIONS_FILE
    if "route_long_name" not in pq.read_schema(path).names:
        raise LoadError(
            f"{path} has no column route_long_name; "
            f"run `peabiru reference gtfs data/raw/gtfs/{gtfs_date}.zip`"
        )


def _check_routes(
    routes: Collection[str],
    route_directions: pd.DataFrame,
    split_points: pd.DataFrame,
) -> None:
    """Checks that every route asked for has something to load."""
    unknown = sorted(set(routes) - set(route_directions["route_id"]))
    if unknown:
        reasons = dict(
            zip(
                split_points["route_id"],
                split_points["excluded_reason"],
                strict=True,
            )
        )
        described = [
            f"{route} (left out by the split: {reasons[route]})"
            if route in reasons
            else route
            for route in unknown
        ]
        raise LoadError(f"the silver has no route {', '.join(described)}")


def _ordered_trip_ids(silver_dir: pathlib.Path) -> pa.Array:
    """Every ``trip_id`` of the collection run, in the order of the keys."""
    column = pq.read_table(silver_dir / build.TRIPS_FILE, columns=["trip_id"])
    trip_ids = column["trip_id"].combine_chunks()
    if trip_ids.null_count or len(pc.unique(trip_ids)) != len(trip_ids):
        raise LoadError(f"{build.TRIPS_FILE} has a null or repeated trip_id")
    return trip_ids.take(pc.sort_indices(trip_ids))


def _with_trip_key(table: pa.Table, trip_ids: pa.Array) -> pa.Table:
    positions = pc.index_in(table["trip_id"], value_set=trip_ids)
    if positions.null_count:
        raise LoadError(f"a trip_id is not in {build.TRIPS_FILE}")
    keys = pc.add(pc.cast(positions, pa.int64()), 1)
    return table.append_column("trip_key", keys)


def _only(table: pa.Table, routes: Collection[str] | None) -> pa.Table:
    """Keeps the rows of some routes, or all of them if None."""
    if routes is None:
        return table
    wanted = pa.array(sorted(routes), pa.string())
    return table.filter(pc.is_in(table["route_id"], value_set=wanted))


def _readings(
    silver_dir: pathlib.Path,
    trip_ids: pa.Array,
    routes: Collection[str] | None,
) -> Iterator[pa.Table]:
    """Streams the readings with a trip, which do not fit in memory at once."""
    columns = ["route_id", "trip_id", *SCHEMAS["src_readings"]]
    columns.remove("trip_key")
    with pq.ParquetFile(silver_dir / build.READINGS_FILE) as file:
        for batch in file.iter_batches(_BATCH_ROWS, columns=columns):
            table = _only(pa.Table.from_batches([batch]), routes)
            table = table.filter(pc.is_valid(table["trip_id"]))
            yield _with_trip_key(table, trip_ids)


def _with_geography(frame: gpd.GeoDataFrame) -> pa.Table:
    """Swaps the geometry for WKB in WGS 84, longitude first."""
    wkb = shapely.to_wkb(frame.geometry.to_crs(_WGS84).to_numpy())
    table = pa.Table.from_pandas(
        pd.DataFrame(frame.drop(columns=frame.geometry.name)),
        preserve_index=False,
    )
    return table.append_column("geography", pa.array(wkb, pa.binary()))


def _with_headsign(
    route_directions: gpd.GeoDataFrame, reference_dir: pathlib.Path
) -> gpd.GeoDataFrame:
    """Adds the headsign of the GTFS.

    Where the return half of a split route has none, it comes from the name of
    the route, or stays null. One that the GTFS gives is never replaced.
    """
    keys = ["route_id", "direction_id"]
    layer = pd.read_parquet(
        reference_dir / gtfs.ROUTE_DIRECTIONS_FILE,
        columns=[*keys, "headsign", "route_long_name"],
    )
    result = route_directions.merge(
        layer[[*keys, "headsign"]], on=keys, how="left"
    )
    outbound = layer[layer["direction_id"] != _RETURN_DIRECTION]
    from_name = {
        row.route_id: return_headsign(row.route_long_name, row.headsign)
        for row in outbound.itertuples()
    }
    is_missing = (
        result["is_split"]
        & (result["direction_id"] == _RETURN_DIRECTION)
        & result["headsign"].isna()
    )
    result.loc[is_missing, "headsign"] = result.loc[is_missing, "route_id"].map(
        from_name
    )
    return result


def _with_shape_arrays(table: pa.Table, frame: gpd.GeoDataFrame) -> pa.Table:
    """Adds the vertices of each shape and their distances along it.

    Args:
        table: The rows of ``frame``, in the same order.
        frame: The route directions, with the lines in the CRS of the silver.

    Returns:
        The table with ``shape_lons``, ``shape_lats`` and
        ``shape_distances_m``.
    """
    lines = frame.geometry.to_numpy()
    degrees = shapely.get_coordinates(frame.geometry.to_crs(_WGS84).to_numpy())
    ends = np.cumsum(shapely.get_num_coordinates(lines))
    offsets = pa.array(np.concatenate([[0], ends]), pa.int32())
    distances = [_distances_along(line) for line in lines]
    for name, values in (
        ("shape_lons", degrees[:, 0]),
        ("shape_lats", degrees[:, 1]),
        ("shape_distances_m", np.concatenate(distances)),
    ):
        arrays = pa.ListArray.from_arrays(offsets, pa.array(values))
        table = table.append_column(name, arrays)
    return table


def _distances_along(line: shapely.LineString) -> np.ndarray:
    """Returns the distance of each vertex from the start of the line."""
    steps = np.diff(shapely.get_coordinates(line), axis=0)
    ends = np.cumsum(np.hypot(steps[:, 0], steps[:, 1]))
    # The sum of the segments may miss the length by a rounding error, and the
    # silver limits the distance of the readings to the length.
    ends = np.minimum(ends, line.length)
    ends[-1] = line.length
    return np.concatenate([[0.0], ends])


def _write(
    name: str, pieces: Iterable[pa.Table], path: pathlib.Path
) -> PreparedTable:
    """Writes the columns of a table, whatever others the pieces have."""
    types = SCHEMAS[name]
    schema = pa.schema(
        [(column, _ARROW_TYPES[kind]) for column, kind in types.items()]
    )
    rows = 0
    estimated_bytes = 0
    with pq.ParquetWriter(path, schema) as writer:
        for piece in pieces:
            table = piece.select(schema.names).cast(schema)
            writer.write_table(table)
            rows += table.num_rows
            estimated_bytes += sum(
                _logical_bytes(table[column], kind)
                for column, kind in types.items()
            )
    return PreparedTable(name, path, rows, estimated_bytes)


def _logical_bytes(column: pa.ChunkedArray, kind: str) -> int:
    """Returns the size of a column in BigQuery (module docstring)."""
    if kind.startswith(_REPEATED):
        elements = pa.chunked_array(
            [chunk.flatten() for chunk in column.chunks],
            type=column.type.value_type,
        )
        return _logical_bytes(elements, kind.removeprefix(_REPEATED))
    present = len(column) - column.null_count
    if kind == "STRING":
        text = pc.sum(pc.binary_length(column)).as_py() or 0
        return _STRING_BYTES * present + text
    if kind == "GEOGRAPHY":
        shapes = shapely.from_wkb(column.to_numpy(zero_copy_only=False))
        vertices = int(shapely.get_num_coordinates(shapes).sum())
        return _GEOGRAPHY_BYTES * present + _VERTEX_BYTES * vertices
    return _FIXED_BYTES[kind] * present


def _send_table(
    client: bigquery.Client, dataset: str, table: PreparedTable
) -> LoadedTable:
    """Replaces one table and returns what BigQuery says about it."""
    parquet_options = bigquery.ParquetOptions()
    # Without it, an array of Parquet arrives as a record with a list inside.
    parquet_options.enable_list_inference = True
    config = bigquery.LoadJobConfig(
        source_format=bigquery.SourceFormat.PARQUET,
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
        schema=[
            bigquery.SchemaField(
                column,
                kind.removeprefix(_REPEATED),
                mode="REPEATED" if kind.startswith(_REPEATED) else "NULLABLE",
            )
            for column, kind in SCHEMAS[table.name].items()
        ],
        parquet_options=parquet_options,
    )
    table_id = f"{client.project}.{dataset}.{table.name}"
    with table.path.open("rb") as file:
        client.load_table_from_file(file, table_id, job_config=config).result()
    stored = client.get_table(table_id)
    if stored.num_rows != table.rows:
        raise LoadError(
            f"{table.name} has {stored.num_rows} rows, not the {table.rows} "
            "sent"
        )
    return LoadedTable(table.name, stored.num_rows, stored.num_bytes)
