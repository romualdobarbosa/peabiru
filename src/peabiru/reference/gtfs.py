"""Route directions and shapes from the SPTrans GTFS zip, in EPSG:31983.

Reads ``trips.txt``, ``routes.txt`` and ``shapes.txt`` straight from the zip
and writes:

- ``shapes.parquet`` (GeoParquet): one LineString per shape, with
  ``shape_id`` and ``length_m``, the length in meters in EPSG:31983.
- ``route_directions.parquet`` (Parquet, no geometry): one row per route
  direction with ``route_id`` (the ``lt-tl`` sign, e.g. ``1012-10``),
  ``direction_id`` (GTFS 0/1, not the API ``sl``; see ADR 0011),
  ``shape_id``, ``headsign`` and ``route_long_name``, the name of the route
  as ``routes.txt`` writes it, the same in both directions.

Both files are sorted by their keys, so the same zip gives the same bytes.
Problems found on the way (a shape with a single point, a route direction
with no shape or with more than one, a route with no name) do not stop the
build: they come back as ``issues`` for the command to list.
"""

import dataclasses
import datetime as dt
import pathlib
import zipfile

import geopandas as gpd
import pandas as pd
import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import pyproj
import shapely

from peabiru.reference import manifest

SOURCE_CRS = "EPSG:4326"
TARGET_CRS = "EPSG:31983"

SOURCE = "SPTrans GTFS"
URL = "https://www.sptrans.com.br/desenvolvedores/"
LICENSE = "SPTrans developer terms of use"

SHAPES_FILE = "shapes.parquet"
ROUTE_DIRECTIONS_FILE = "route_directions.parquet"

_ROUTE_DIRECTIONS_SCHEMA = pa.schema(
    [
        ("route_id", pa.string()),
        ("direction_id", pa.int64()),
        ("shape_id", pa.string()),
        ("headsign", pa.string()),
        ("route_long_name", pa.string()),
    ]
)


@dataclasses.dataclass(frozen=True)
class BuildResult:
    """What ``build`` wrote.

    Attributes:
        shapes: number of shapes written.
        route_directions: number of route directions written.
        issues: problems found in the GTFS, one sentence each.
    """

    shapes: int
    route_directions: int
    issues: list[str]


def _read_txt(
    archive: zipfile.ZipFile,
    name: str,
    column_types: dict[str, pa.DataType],
    optional: frozenset[str] = frozenset(),
) -> pd.DataFrame:
    """Reads one GTFS table with the given column types.

    Columns in ``column_types`` but not in ``optional`` must exist. Missing
    optional columns come back full of nulls. Empty fields are nulls.
    """
    options = pacsv.ConvertOptions(
        column_types=column_types,
        include_columns=list(column_types),
        include_missing_columns=True,
        strings_can_be_null=True,
    )
    with archive.open(name) as file:
        header = file.readline().decode("utf-8-sig")
        missing = {
            column
            for column in column_types
            if column not in optional and column not in header
        }
        if missing:
            raise ValueError(f"{name} lacks columns {sorted(missing)}")
        file.seek(0)
        table = pacsv.read_csv(file, convert_options=options)
    return table.to_pandas()


def read_shapes(
    zip_path: pathlib.Path,
) -> tuple[gpd.GeoDataFrame, list[str]]:
    """Builds one LineString per shape, in EPSG:31983, sorted by shape_id.

    Args:
        zip_path: the GTFS zip.

    Returns:
        The shapes (``shape_id``, ``length_m``, ``geometry``) and the issues
        found. Shapes with fewer than two points are left out and listed.
    """
    with zipfile.ZipFile(zip_path) as archive:
        points = _read_txt(
            archive,
            "shapes.txt",
            {
                "shape_id": pa.string(),
                "shape_pt_lat": pa.float64(),
                "shape_pt_lon": pa.float64(),
                "shape_pt_sequence": pa.int64(),
            },
        )
    points = points.sort_values(
        ["shape_id", "shape_pt_sequence"], kind="stable"
    )
    sizes = points.groupby("shape_id").size()
    short = sorted(sizes[sizes < 2].index)  # noqa: PLR2004 (a line needs 2)
    issues = [f"shape {shape_id} has a single point" for shape_id in short]
    points = points[~points["shape_id"].isin(short)]

    transformer = pyproj.Transformer.from_crs(
        SOURCE_CRS, TARGET_CRS, always_xy=True
    )
    x, y = transformer.transform(
        points["shape_pt_lon"].to_numpy(), points["shape_pt_lat"].to_numpy()
    )
    codes, shape_ids = points["shape_id"].factorize()
    lines = shapely.linestrings(x, y, indices=codes)

    shapes = gpd.GeoDataFrame(
        {"shape_id": shape_ids.astype(str)},
        geometry=lines,
        crs=TARGET_CRS,
    )
    shapes.insert(1, "length_m", shapes.geometry.length)
    return shapes, issues


def read_route_directions(
    zip_path: pathlib.Path,
) -> tuple[pd.DataFrame, list[str]]:
    """Picks the shape and headsign of each route direction from trips.txt.

    The name of the route comes from routes.txt. When the trips of a route
    direction disagree, the (shape, headsign) pair with the most trips wins,
    ties going to the smallest ``shape_id``.

    Args:
        zip_path: the GTFS zip.

    Returns:
        One row per route direction, sorted by ``route_id`` and
        ``direction_id``, and the issues found. A route direction whose trips
        have no shape keeps ``shape_id`` as None and is listed, and so does
        a route without a name with its ``route_long_name``.
    """
    with zipfile.ZipFile(zip_path) as archive:
        trips = _read_txt(
            archive,
            "trips.txt",
            {
                "route_id": pa.string(),
                "trip_id": pa.string(),
                "direction_id": pa.int64(),
                "shape_id": pa.string(),
                "trip_headsign": pa.string(),
            },
            optional=frozenset({"shape_id", "trip_headsign"}),
        )
        routes = _read_txt(
            archive,
            "routes.txt",
            {"route_id": pa.string(), "route_long_name": pa.string()},
        )
    trips = trips.rename(columns={"trip_headsign": "headsign"})
    keys = ["route_id", "direction_id"]
    counts = (
        trips.groupby([*keys, "shape_id", "headsign"], dropna=False)
        .size()
        .reset_index(name="trips")
    )
    counts["has_shape"] = counts["shape_id"].notna()
    counts = counts.sort_values(
        [*keys, "has_shape", "trips", "shape_id", "headsign"],
        ascending=[True, True, False, False, True, True],
        na_position="last",
        kind="stable",
    )
    chosen = counts.drop_duplicates(keys, keep="first")

    issues = []
    shapes_per_key = counts.dropna(subset=["shape_id"]).groupby(keys)
    for (route_id, direction_id), group in shapes_per_key["shape_id"]:
        shape_ids = sorted(group.unique())
        if len(shape_ids) > 1:
            picked = chosen.set_index(keys).loc[(route_id, direction_id)]
            issues.append(
                f"route direction {route_id}/{direction_id} has "
                f"{len(shape_ids)} shapes ({', '.join(shape_ids)}); "
                f"using {picked['shape_id']}"
            )
    for row in chosen[~chosen["has_shape"]].itertuples():
        issues.append(
            f"route direction {row.route_id}/{row.direction_id} has no shape"
        )

    route_directions = chosen[
        ["route_id", "direction_id", "shape_id", "headsign"]
    ].merge(routes, on="route_id", how="left", validate="many_to_one")
    unnamed = route_directions["route_long_name"].isna()
    for route_id in route_directions.loc[unnamed, "route_id"].unique():
        issues.append(f"route {route_id} has no name in routes.txt")
    route_directions = route_directions.astype(object).where(
        route_directions.notna(), None
    )
    route_directions["direction_id"] = route_directions["direction_id"].astype(
        "int64"
    )
    return route_directions, sorted(issues)


def feed_date_from_path(zip_path: pathlib.Path) -> str | None:
    """Returns the ISO date in the zip name (``2026-12-17.zip``), if any."""
    try:
        return dt.date.fromisoformat(zip_path.stem).isoformat()
    except ValueError:
        return None


def build(
    zip_path: pathlib.Path,
    out_dir: pathlib.Path,
    feed_date: str | None = None,
) -> BuildResult:
    """Writes shapes, route directions and their manifest entries.

    Args:
        zip_path: the GTFS zip.
        out_dir: directory for the Parquet files and ``manifest.json``.
        feed_date: ISO date of the GTFS download. Defaults to the date in
            the zip name.

    Returns:
        The counts written and the issues found.

    Raises:
        ValueError: no ``feed_date`` and no date in the zip name.
    """
    feed_date = feed_date or feed_date_from_path(zip_path)
    if feed_date is None:
        raise ValueError(f"no date in {zip_path.name}; pass the feed date")

    shapes, shape_issues = read_shapes(zip_path)
    route_directions, route_issues = read_route_directions(zip_path)
    known = set(shapes["shape_id"])
    missing = [
        f"route direction {row.route_id}/{row.direction_id} uses shape "
        f"{row.shape_id}, missing from shapes.txt"
        for row in route_directions.itertuples()
        if row.shape_id is not None and row.shape_id not in known
    ]

    out_dir.mkdir(parents=True, exist_ok=True)
    shapes.to_parquet(out_dir / SHAPES_FILE, index=False)
    pq.write_table(
        pa.Table.from_pandas(
            route_directions,
            schema=_ROUTE_DIRECTIONS_SCHEMA,
            preserve_index=False,
        ),
        out_dir / ROUTE_DIRECTIONS_FILE,
    )

    common = {
        "source": SOURCE,
        "url": URL,
        "date": feed_date,
        "license": LICENSE,
        "input_file": zip_path.name,
    }
    manifest.update(
        out_dir / manifest.FILE_NAME,
        [
            manifest.Entry(
                file=SHAPES_FILE,
                crs=TARGET_CRS,
                feature_count=len(shapes),
                **common,
            ),
            manifest.Entry(
                file=ROUTE_DIRECTIONS_FILE,
                crs=None,
                feature_count=len(route_directions),
                **common,
            ),
        ],
    )
    return BuildResult(
        shapes=len(shapes),
        route_directions=len(route_directions),
        issues=shape_issues + route_issues + missing,
    )
