"""Stops of each route direction, with their distance along route.

Writes ``stops.parquet`` (GeoParquet, EPSG:31983): one row per stop visit of
each route direction, with ``route_id``, ``direction_id``, ``stop_sequence``
(from ``stop_times.txt``), ``stop_id``, ``stop_name``, ``distance_along_m``
(meters along the shape from its start to the stop's projection),
``distance_from_shape_m`` (meters from the stop to that projection) and
the stop point. The same stop shows up twice when a trip visits it twice, as the
start and end of a circular route.

The stop list of a route direction comes from one of its trips that uses
the route direction's shape: the one with the most stops, ties going to the
smallest ``trip_id``.

Distance along route is computed, not read from ``shape_dist_traveled``. The
SPTrans GTFS fills that column with zeros in ``shapes.txt`` and leaves it out
of ``stop_times.txt``, so there is nothing to trust.

Projecting each stop on the nearest point of the whole shape fails where the
shape uses a street both ways, as circular routes do: a stop on the way back
lands on the way out. Instead, each stop gets one candidate projection per
shape segment, plus the end of the shape, and a dynamic program picks one
candidate per stop so that distances never decrease along ``stop_sequence``
and the sum of the distances from the shape is the smallest. This is the
forward window of
ADR 0012 applied to the whole trip at once. Adding the shape end as a
candidate keeps every stop list solvable; stops forced there show up through
their distance from the shape.

Stops farther than ``MAX_STOP_DISTANCE_FROM_SHAPE_M`` from their shape are
kept and come back as issues, as do route directions whose stops cannot be
placed.
"""

import dataclasses
import pathlib
import zipfile

import geopandas as gpd
import numpy as np
import pandas as pd
import pyarrow as pa
import pyproj
import shapely

from peabiru.reference import gtfs
from peabiru.reference import manifest

STOPS_FILE = "stops.parquet"

# Largest expected distance between a stop's GTFS coordinate and the shape
# of its route direction. Stops sit on the sidewalk or on a corridor
# platform, up to about 30 m from a shape drawn on the street axis. Farther
# than this, the coordinate is probably wrong or the stop was matched to
# the wrong shape: the stop stays in the file and is listed as an issue.
MAX_STOP_DISTANCE_FROM_SHAPE_M = 50.0

_COLUMNS = [
    "route_id",
    "direction_id",
    "stop_sequence",
    "stop_id",
    "stop_name",
    "distance_along_m",
    "distance_from_shape_m",
]


@dataclasses.dataclass(frozen=True)
class BuildResult:
    """What ``build`` wrote.

    Attributes:
        stops: number of rows written (stop visits per route direction).
        issues: problems found, one sentence each.
    """

    stops: int
    issues: list[str]


def locate_along(
    line: shapely.LineString, points: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Places points along a line in order, never going backwards.

    Args:
        line: the shape, in a metric CRS.
        points: array of shape ``(n, 2)`` with the stops in visit order.

    Returns:
        Two arrays of length ``n``: the distance along the line of each
        point's projection, non-decreasing, and the distance from each
        point to its projection. Among the orderings allowed, the one with
        the smallest sum of point-to-projection distances wins.
    """
    coords = np.asarray(line.coords)[:, :2]
    start, end = coords[:-1], coords[1:]
    delta = end - start
    length2 = np.einsum("ij,ij->i", delta, delta)
    cumulative = np.concatenate([[0.0], np.cumsum(np.sqrt(length2))])

    # One candidate per segment: the closest point of that segment.
    offset = points[:, None, :] - start[None, :, :]
    with np.errstate(invalid="ignore", divide="ignore"):
        t = np.einsum("nij,ij->ni", offset, delta) / length2
    t = np.clip(np.nan_to_num(t, nan=0.0), 0.0, 1.0)
    closest = start[None, :, :] + t[:, :, None] * delta[None, :, :]
    from_shape = np.linalg.norm(points[:, None, :] - closest, axis=2)
    along = cumulative[:-1][None, :] + t * np.sqrt(length2)[None, :]

    # Plus the end of the shape, so every stop has a reachable candidate.
    from_shape = np.hstack(
        [from_shape, np.linalg.norm(points - coords[-1], axis=1)[:, None]]
    )
    along = np.hstack([along, np.full((len(points), 1), cumulative[-1])])

    # Candidates are sorted by distance along the line in every row, so the
    # best predecessor of a candidate is a prefix minimum of the row above.
    count = along.shape[1]
    indices = np.arange(count)
    cost = from_shape[0].copy()
    back = np.zeros((len(points), count), dtype=np.int64)
    for row in range(1, len(points)):
        before = np.concatenate([[np.inf], np.minimum.accumulate(cost)[:-1]])
        new_minimum = cost < before
        best_index = np.maximum.accumulate(np.where(new_minimum, indices, 0))
        best_cost = np.minimum.accumulate(cost)
        reach = np.searchsorted(along[row - 1], along[row], side="right") - 1
        reachable = reach >= 0
        safe = np.where(reachable, reach, 0)
        back[row] = best_index[safe]
        cost = np.where(reachable, best_cost[safe], np.inf) + from_shape[row]

    chosen = np.empty(len(points), dtype=np.int64)
    chosen[-1] = int(np.argmin(cost))
    for row in range(len(points) - 1, 0, -1):
        chosen[row - 1] = back[row, chosen[row]]
    rows = np.arange(len(points))
    return along[rows, chosen], from_shape[rows, chosen]


def _read_inputs(
    zip_path: pathlib.Path,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Reads trips, stop times and stops (projected) from the zip."""
    with zipfile.ZipFile(zip_path) as archive:
        trips = gtfs._read_txt(
            archive,
            "trips.txt",
            {
                "route_id": pa.string(),
                "trip_id": pa.string(),
                "direction_id": pa.int64(),
                "shape_id": pa.string(),
            },
            optional=frozenset({"shape_id"}),
        )
        stop_times = gtfs._read_txt(
            archive,
            "stop_times.txt",
            {
                "trip_id": pa.string(),
                "stop_id": pa.string(),
                "stop_sequence": pa.int64(),
            },
        )
        stops = gtfs._read_txt(
            archive,
            "stops.txt",
            {
                "stop_id": pa.string(),
                "stop_name": pa.string(),
                "stop_lat": pa.float64(),
                "stop_lon": pa.float64(),
            },
            optional=frozenset({"stop_name"}),
        )
    transformer = pyproj.Transformer.from_crs(
        gtfs.SOURCE_CRS, gtfs.TARGET_CRS, always_xy=True
    )
    stops["x"], stops["y"] = transformer.transform(
        stops["stop_lon"].to_numpy(), stops["stop_lat"].to_numpy()
    )
    return trips, stop_times, stops


def _pick_trips(trips: pd.DataFrame, stop_times: pd.DataFrame) -> pd.DataFrame:
    """Returns one trip per (route_id, direction_id, shape_id).

    The trip with the most stop times wins, ties going to the smallest
    ``trip_id``.
    """
    sizes = stop_times.groupby("trip_id").size().rename("stop_count")
    candidates = trips.dropna(subset=["shape_id"]).join(
        sizes, on="trip_id", how="inner"
    )
    keys = ["route_id", "direction_id", "shape_id"]
    candidates = candidates.sort_values(
        [*keys, "stop_count", "trip_id"],
        ascending=[True, True, True, False, True],
        kind="stable",
    )
    return candidates.drop_duplicates(keys, keep="first")[[*keys, "trip_id"]]


def read_stops(
    zip_path: pathlib.Path,
    shapes: gpd.GeoDataFrame,
    route_directions: pd.DataFrame,
    max_distance_from_shape_m: float = MAX_STOP_DISTANCE_FROM_SHAPE_M,
) -> tuple[gpd.GeoDataFrame, list[str]]:
    """Places the stops of each route direction along its shape.

    Args:
        zip_path: the GTFS zip.
        shapes: the shapes from ``gtfs.read_shapes``, in EPSG:31983.
        route_directions: the route directions from
            ``gtfs.read_route_directions``.
        max_distance_from_shape_m: stops farther than this from their shape
            are listed as issues.

    Returns:
        The stops, sorted by ``route_id``, ``direction_id`` and
        ``stop_sequence``, and the issues found.
    """
    trips, stop_times, stop_points = _read_inputs(zip_path)
    picked = _pick_trips(trips, stop_times).set_index(
        ["route_id", "direction_id", "shape_id"]
    )["trip_id"]
    times_by_trip = dict(
        tuple(
            stop_times[stop_times["trip_id"].isin(set(picked))]
            .sort_values(["trip_id", "stop_sequence"], kind="stable")
            .groupby("trip_id")
        )
    )
    stop_points = stop_points.drop_duplicates("stop_id").set_index("stop_id")
    lines = shapes.set_index("shape_id").geometry

    frames = []
    issues = []
    for row in route_directions.itertuples():
        name = f"route direction {row.route_id}/{row.direction_id}"
        if row.shape_id is None:
            issues.append(f"{name} has no shape; its stops are left out")
            continue
        if row.shape_id not in lines.index:
            issues.append(
                f"{name} uses shape {row.shape_id}, missing from shapes; "
                "its stops are left out"
            )
            continue
        key = (row.route_id, row.direction_id, row.shape_id)
        if key not in picked.index:
            issues.append(f"{name} has no stop times")
            continue
        times = times_by_trip[picked.loc[key]]
        known = times["stop_id"].isin(stop_points.index)
        issues.extend(
            f"stop {stop_id} of {name} is missing from stops.txt"
            for stop_id in times.loc[~known, "stop_id"]
        )
        times = times[known]
        if times.empty:
            continue
        located = stop_points.loc[times["stop_id"]]
        along, from_shape = locate_along(
            lines.loc[row.shape_id], located[["x", "y"]].to_numpy()
        )
        frame = pd.DataFrame(
            {
                "route_id": row.route_id,
                "direction_id": row.direction_id,
                "stop_sequence": times["stop_sequence"].to_numpy(),
                "stop_id": times["stop_id"].to_numpy(),
                "stop_name": located["stop_name"].to_numpy(),
                "distance_along_m": along,
                "distance_from_shape_m": from_shape,
                "x": located["x"].to_numpy(),
                "y": located["y"].to_numpy(),
            }
        )
        frames.append(frame)
        issues.extend(
            f"stop {far.stop_id} (sequence {far.stop_sequence}) of {name} "
            f"is {far.distance_from_shape_m:.1f} m from its shape "
            f"{row.shape_id}, over the {max_distance_from_shape_m:.1f} m limit"
            for far in frame[
                frame["distance_from_shape_m"] > max_distance_from_shape_m
            ].itertuples()
        )

    table = (
        pd.concat(frames, ignore_index=True)
        if frames
        else pd.DataFrame(columns=[*_COLUMNS, "x", "y"])
    )
    table = table.sort_values(
        ["route_id", "direction_id", "stop_sequence"], kind="stable"
    ).reset_index(drop=True)
    result = gpd.GeoDataFrame(
        table[_COLUMNS].astype(
            {
                "direction_id": "int64",
                "stop_sequence": "int64",
                "distance_along_m": "float64",
                "distance_from_shape_m": "float64",
            }
        ),
        geometry=shapely.points(
            table["x"].to_numpy(dtype=float), table["y"].to_numpy(dtype=float)
        ),
        crs=gtfs.TARGET_CRS,
    )
    return result, issues


def build(
    zip_path: pathlib.Path,
    out_dir: pathlib.Path,
    feed_date: str,
    max_distance_from_shape_m: float = MAX_STOP_DISTANCE_FROM_SHAPE_M,
) -> BuildResult:
    """Writes ``stops.parquet`` and its manifest entry.

    Runs after ``gtfs.build``: reads the shapes and route directions it
    wrote in ``out_dir``, so the stops match them.

    Args:
        zip_path: the GTFS zip ``gtfs.build`` read.
        out_dir: directory with ``shapes.parquet`` and
            ``route_directions.parquet``, and where ``stops.parquet`` goes.
        feed_date: ISO date of the GTFS download.
        max_distance_from_shape_m: stops farther than this from their shape
            are listed as issues.

    Returns:
        The number of rows written and the issues found.
    """
    shapes = gpd.read_parquet(out_dir / gtfs.SHAPES_FILE)
    route_directions = pd.read_parquet(out_dir / gtfs.ROUTE_DIRECTIONS_FILE)
    route_directions = route_directions.astype(object).where(
        route_directions.notna(), None
    )
    table, issues = read_stops(
        zip_path,
        shapes,
        route_directions,
        max_distance_from_shape_m=max_distance_from_shape_m,
    )
    table.to_parquet(out_dir / STOPS_FILE, index=False)
    manifest.update(
        out_dir / manifest.FILE_NAME,
        [
            manifest.Entry(
                file=STOPS_FILE,
                source=gtfs.SOURCE,
                url=gtfs.URL,
                date=feed_date,
                license=gtfs.LICENSE,
                crs=gtfs.TARGET_CRS,
                feature_count=len(table),
                input_file=zip_path.name,
            )
        ],
    )
    return BuildResult(stops=len(table), issues=issues)
