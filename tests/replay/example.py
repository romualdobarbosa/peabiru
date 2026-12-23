"""A made-up gold with known answers, and the example file of the site.

``python tests/replay/example.py`` writes ``site/src/test/fixtures/`` again.
The expected points are written here by hand, not taken from the output.

The run goes from 17:05 to 17:05 of the next day, so hour 17 has two parts.
"""

import datetime as dt
import hashlib
import json
import pathlib
import tempfile

import geopandas as gpd
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

from peabiru.replay import export

ROOT = pathlib.Path(__file__).parents[2]
FIXTURES = ROOT / "site" / "src" / "test" / "fixtures"
EXAMPLE_FILE = "trips-17.bin.gz"
EXPECTED_FILE = "trips-17.expected.json"

RUN_ID = "example-run"
ORIGIN = dt.datetime(2026, 12, 21, 20, 5, tzinfo=dt.UTC)
# 17:05 in São Paulo, with the fraction that a real window has.
WINDOW = {
    "start": "2026-12-21T20:05:00.396Z",
    "end": "2026-12-22T20:05:00.643Z",
}
NOW = dt.datetime(2026, 12, 23, 12, 0, tzinfo=dt.UTC)
BOUNDS = {"west": -46.85, "south": -24.03, "east": -46.34, "north": -23.33}

# Cut at 500 m of each end, and at 10% (200 m) in the short one.
ROUTES = [
    ("1000-10", 0, 10_000.0, "Term. Lapa"),
    ("2000-10", 1, 2_000.0, None),
]
_DAY = 86_400

# Longitude, latitude and distance of each vertex. The first one turns twice
# at almost the same distance, far from the line between the readings there.
SHAPES = [
    [
        (-46.59, -23.54, 0.0),
        (-46.60, -23.56, 4500.0),
        (-46.605, -23.565, 4501.0),
        (-46.64, -23.59, 10_000.0),
    ],
    [(-46.70, -23.60, 0.0), (-46.706, -23.606, 2000.0)],
]

# Trip key, route and points: seconds since 17:05:00, lon, lat, distance.
TRIPS = [
    # Crosses 18:00 (second 3300). Two vertices come in, at 3210 and at 3210.06,
    # which is the same second.
    (
        1,
        0,
        [
            (3180, -46.60, -23.55, 4000.0),
            (3240, -46.61, -23.56, 5000.0),
            (3330, -46.62, -23.57, 6000.0),
            (3390, -46.63, -23.58, 7000.0),
        ],
    ),
    # On both sides of the two limits.
    (
        2,
        1,
        [
            (60, -46.70, -23.60, 0.0),
            (105, -46.701, -23.601, 199.9),
            (150, -46.702, -23.602, 200.0),
            (195, -46.703, -23.603, 1000.0),
            (240, -46.704, -23.604, 1800.0),
            (285, -46.705, -23.605, 1800.1),
        ],
    ),
    # From corner to corner: the jumps do not fit in 16 bits with a sign.
    (
        3,
        0,
        [
            (600, -46.85, -24.03, 1000.0),
            (645, -46.34, -23.33, 2000.0),
            (690, -46.85, -23.33, 3000.0),
        ],
    ),
    # In the second part of hour 17, which begins at second 86100. The slack
    # has the points from 85920 on and the one before them.
    (
        4,
        0,
        [
            (_DAY - 1000, -46.48, -23.48, 1000.0),
            (_DAY - 600, -46.49, -23.49, 2000.0),
            (_DAY - 360, -46.50, -23.50, 3000.0),
            (_DAY - 240, -46.51, -23.51, 3500.0),
            (_DAY - 60, -46.52, -23.52, 4000.0),
        ],
    ),
    # A pause of 70200 s, which does not fit in 16 bits.
    (
        5,
        0,
        [
            (1500, -46.55, -23.65, 1000.0),
            (71_700, -46.56, -23.66, 2000.0),
        ],
    ),
    # Only before the window: it goes away.
    (6, 0, [(-90, -46.6, -23.6, 1000.0), (-45, -46.6, -23.6, 1100.0)]),
    # A jump of 6000 m in 45 s: no vertices, and a break at the point after.
    (
        7,
        0,
        [
            (2000, -46.60, -23.55, 1000.0),
            (2045, -46.64, -23.59, 7000.0),
            (2090, -46.641, -23.59, 7100.0),
        ],
    ),
]

EXPECTED = {
    "file": EXAMPLE_FILE,
    "bounds": BOUNDS,
    "intervals": [
        {"start_secs": 0, "end_secs": 3300},
        {"start_secs": 86_100, "end_secs": 86_401},
    ],
    "trips": [
        {
            "route_index": 0,
            "seconds": [3180, 3210, 3210, 3240, 3330],
            "lons": [-46.60, -46.60, -46.605, -46.61, -46.62],
            "lats": [-23.55, -23.56, -23.565, -23.56, -23.57],
            "flags": [0, 0, 0, 0, 0],
        },
        {
            "route_index": 1,
            "seconds": [60, 105, 150, 195, 240, 285],
            "lons": [-46.70, -46.701, -46.702, -46.703, -46.704, -46.705],
            "lats": [-23.60, -23.601, -23.602, -23.603, -23.604, -23.605],
            "flags": [1, 1, 0, 0, 0, 1],
        },
        {
            "route_index": 0,
            "seconds": [600, 645, 690],
            "lons": [-46.85, -46.34, -46.85],
            "lats": [-24.03, -23.33, -23.33],
            "flags": [0, 0, 0],
        },
        {
            "route_index": 0,
            "seconds": [1500, 71_700],
            "lons": [-46.55, -46.56],
            "lats": [-23.65, -23.66],
            "flags": [0, 0],
        },
        {
            "route_index": 0,
            "seconds": [2000, 2045, 2090],
            "lons": [-46.60, -46.64, -46.641],
            "lats": [-23.55, -23.59, -23.59],
            "flags": [0, 2, 0],
        },
        {
            "route_index": 0,
            "seconds": [85_800, 86_040, 86_160, 86_340],
            "lons": [-46.49, -46.50, -46.51, -46.52],
            "lats": [-23.49, -23.50, -23.51, -23.52],
            "flags": [0, 0, 0, 0],
        },
    ],
}


def write_gold(gold_dir: pathlib.Path, run_id: str = RUN_ID) -> pathlib.Path:
    """Writes the tables that the replay reads, and their manifest."""
    directory = gold_dir / run_id
    directory.mkdir(parents=True)
    utc = pa.timestamp("us", tz="UTC")
    trips = pa.table(
        {
            "trip_key": [key for key, _, _ in TRIPS],
            "route_id": [ROUTES[route][0] for _, route, _ in TRIPS],
            "direction_id": [ROUTES[route][1] for _, route, _ in TRIPS],
            "started_at": pa.array(
                [
                    ORIGIN + dt.timedelta(seconds=points[0][0])
                    for _, _, points in TRIPS
                ],
                utc,
            ),
            "ended_at": pa.array(
                [
                    ORIGIN + dt.timedelta(seconds=points[-1][0])
                    for _, _, points in TRIPS
                ],
                utc,
            ),
            "instants": pa.array(
                [
                    [ORIGIN + dt.timedelta(seconds=p[0]) for p in points]
                    for _, _, points in TRIPS
                ],
                pa.list_(utc),
            ),
            "lons": [[p[1] for p in points] for _, _, points in TRIPS],
            "lats": [[p[2] for p in points] for _, _, points in TRIPS],
            "distances_m": [[p[3] for p in points] for _, _, points in TRIPS],
        }
    )
    names = ["route_id", "direction_id", "length_m", "headsign"]
    columns = [list(column) for column in zip(*ROUTES, strict=True)]
    shapes = {
        name: [[vertex[axis] for vertex in shape] for shape in SHAPES]
        for axis, name in enumerate(
            ["shape_lons", "shape_lats", "shape_distances_m"]
        )
    }
    routes = pa.table(dict(zip(names, columns, strict=True)) | shapes)
    hour = {"local_date": [dt.date(2026, 12, 21)], "hour": [18]}
    line = {"route_id": ["1000-10"]}
    speed = {"distance_m": [1000.0], "duration_secs": [300.0]}
    headway = {
        "trip_key": [1],
        "headway_secs": [600.0],
        "is_out_of_service": [False],
        "is_near_terminal": [False],
    }
    wait = {
        "headway_count": [1],
        "bunched_count": [0],
        "gap_count": [0],
        "headway_sum_secs": [600.0],
        "headway_sq_sum": [360_000.0],
        "scheduled_product_sum": [360_000.0],
    }
    no_corridor = {"corridor_id": pa.array([None], pa.string())}
    tables = {
        "replay_trips": trips,
        "route_directions": routes,
        "route_speed_hourly": pa.table(line | hour | speed),
        "corridor_speed_hourly": pa.table(no_corridor | hour | speed),
        "route_wait_hourly": pa.table(line | hour | wait),
        "headways": pa.table(line | hour | headway),
    }
    for name, table in tables.items():
        pq.write_table(table, directory / f"{name}.parquet")
    corridors = gpd.GeoDataFrame(
        {"corridor_id": [7], "corridor_name": ["CORREDOR SUL"]},
        geometry=[
            shapely.MultiLineString([[(-46.63, -23.55), (-46.62, -23.55)]])
        ],
        crs="OGC:CRS84",
    ).rename_geometry("geography")
    corridors.to_parquet(directory / "corridors.parquet", index=False)
    write_gold_manifest(directory, run_id)
    return directory


def write_gold_manifest(
    directory: pathlib.Path,
    run_id: str = RUN_ID,
    window: dict[str, str] | None = WINDOW,
) -> None:
    """Writes the manifest of the tables that are in the folder."""
    tables = {}
    for path in sorted(directory.glob("*.parquet")):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        tables[path.stem] = {"file": path.name, "sha256": digest}
    manifest = {"run_id": run_id, "tables": tables}
    if window is not None:
        manifest["window"] = window
    (directory / "manifest.json").write_text(json.dumps(manifest))


def export_example(
    work_dir: pathlib.Path, now: dt.datetime = NOW
) -> pathlib.Path:
    """Exports the made-up run and returns the folder written."""
    if not (work_dir / "gold").exists():
        write_gold(work_dir / "gold")
    result = export.export_replay(
        RUN_ID, work_dir / "gold", work_dir / "site", now=now
    )
    return result.directory


def expected_text() -> str:
    """The expected points as the text of the JSON file."""
    return json.dumps(EXPECTED, indent=1) + "\n"


def main() -> None:
    """Writes the example file and its expected points for the site."""
    with tempfile.TemporaryDirectory() as work_dir:
        directory = export_example(pathlib.Path(work_dir))
        FIXTURES.mkdir(parents=True, exist_ok=True)
        data = (directory / EXAMPLE_FILE).read_bytes()
    (FIXTURES / EXAMPLE_FILE).write_bytes(data)
    (FIXTURES / EXPECTED_FILE).write_text(expected_text(), encoding="utf-8")


if __name__ == "__main__":
    main()
