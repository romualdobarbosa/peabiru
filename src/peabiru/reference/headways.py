"""Scheduled headways per route direction, from the GTFS ``frequencies.txt``.

Writes ``scheduled_headways.parquet`` (Parquet, no geometry), one row per
route direction and time band, sorted by ``route_id``, ``direction_id`` and
``start_secs``:

- ``route_id`` and ``direction_id``: the route direction, as in
  ``route_directions.parquet``.
- ``start_secs`` and ``end_secs``: the band, in seconds since the start of
  the service day. GTFS times go past ``24:00:00`` for service after
  midnight (``25:30:00`` is 91800), so the values are kept as they are and
  can exceed 86400; wrapping them would put a 01:30 band before the 04:00
  one of the same service day.
- ``headway_secs``: the scheduled headway, in seconds.

``frequencies.txt`` is per trip. The SPTrans GTFS has one trip per route
direction carrying the bands of the whole day, so each route direction
takes the bands of a single trip: the one with the most bands, ties going
to the smallest ``trip_id``. Mixing bands of several trips could give
overlapping bands with different headways, and a stop passage would match
two promises. Route directions with frequencies in more than one trip, with
no frequencies at all, and frequencies of unknown trips are listed as
issues for the command to print.
"""

import dataclasses
import pathlib
import re
import zipfile

import geopandas as gpd
import pyarrow as pa
import pyarrow.parquet as pq

from peabiru.reference import gtfs
from peabiru.reference import manifest

SCHEDULED_HEADWAYS_FILE = "scheduled_headways.parquet"

_SCHEMA = pa.schema(
    [
        ("route_id", pa.string()),
        ("direction_id", pa.int64()),
        ("start_secs", pa.int64()),
        ("end_secs", pa.int64()),
        ("headway_secs", pa.int64()),
    ]
)
_COLUMNS = _SCHEMA.names
_KEYS = ["route_id", "direction_id"]
_TIME = re.compile(r"(\d+):([0-5]\d):([0-5]\d)")


@dataclasses.dataclass(frozen=True)
class BuildResult:
    """What ``build`` wrote.

    Attributes:
        scheduled_headways: number of rows (route direction and band).
        issues: problems found in the GTFS, one sentence each.
    """

    scheduled_headways: int
    issues: list[str]


def parse_gtfs_time(text: str) -> int:
    """Converts a GTFS ``H:MM:SS`` time to seconds since the service day.

    Hours may go past 24 for service after midnight.

    Args:
        text: the time, e.g. ``"04:00:00"`` or ``"25:30:00"``.

    Returns:
        Seconds since the start of the service day.

    Raises:
        ValueError: the text is not a GTFS time.
    """
    match = _TIME.fullmatch(text)
    if match is None:
        raise ValueError(f"not a GTFS time: {text!r}")
    hours, minutes, seconds = (int(part) for part in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def read_scheduled_headways(
    zip_path: pathlib.Path,
) -> tuple[gpd.pd.DataFrame, list[str]]:
    """Builds the scheduled headways of each route direction.

    Args:
        zip_path: the GTFS zip. ``frequencies.txt`` is optional in GTFS;
            without it every route direction is listed as an issue.

    Returns:
        The bands (columns as in the module docstring), sorted, and the
        issues found.
    """
    with zipfile.ZipFile(zip_path) as archive:
        trips = gtfs._read_txt(
            archive,
            "trips.txt",
            {
                "route_id": pa.string(),
                "trip_id": pa.string(),
                "direction_id": pa.int64(),
            },
        )
        if "frequencies.txt" in archive.namelist():
            frequencies = gtfs._read_txt(
                archive,
                "frequencies.txt",
                {
                    "trip_id": pa.string(),
                    "start_time": pa.string(),
                    "end_time": pa.string(),
                    "headway_secs": pa.int64(),
                },
            )
        else:
            frequencies = gpd.pd.DataFrame(
                columns=["trip_id", "start_time", "end_time", "headway_secs"]
            )

    issues = [
        f"frequencies of trip {trip_id}, missing from trips.txt"
        for trip_id in sorted(
            set(frequencies["trip_id"]) - set(trips["trip_id"])
        )
    ]

    bands = frequencies.merge(trips, on="trip_id", how="inner")
    bands["start_secs"] = bands["start_time"].map(parse_gtfs_time)
    bands["end_secs"] = bands["end_time"].map(parse_gtfs_time)

    per_trip = (
        bands.groupby([*_KEYS, "trip_id"]).size().reset_index(name="bands")
    )
    per_trip = per_trip.sort_values(
        [*_KEYS, "bands", "trip_id"],
        ascending=[True, True, False, True],
        kind="stable",
    )
    chosen = per_trip.drop_duplicates(_KEYS, keep="first")
    for key, group in per_trip.groupby(_KEYS)["trip_id"]:
        if len(group) > 1:
            picked = chosen.set_index(_KEYS).loc[key, "trip_id"]
            issues.append(
                f"route direction {key[0]}/{key[1]} has frequencies in "
                f"{len(group)} trips ({', '.join(sorted(group))}); "
                f"using {picked}"
            )

    with_bands = set(
        zip(chosen["route_id"], chosen["direction_id"], strict=True)
    )
    all_keys = trips[_KEYS].drop_duplicates().itertuples(index=False)
    issues.extend(
        f"route direction {route_id}/{direction_id} has no frequencies"
        for route_id, direction_id in all_keys
        if (route_id, direction_id) not in with_bands
    )

    table = bands[bands["trip_id"].isin(chosen["trip_id"])]
    table = table.sort_values(
        [*_KEYS, "start_secs", "end_secs"], kind="stable"
    )[_COLUMNS].reset_index(drop=True)
    table = table.astype(
        {column: "int64" for column in _COLUMNS if column != "route_id"}
    )
    return table, sorted(issues)


def build(
    zip_path: pathlib.Path,
    out_dir: pathlib.Path,
    feed_date: str,
) -> BuildResult:
    """Writes ``scheduled_headways.parquet`` and its manifest entry.

    Args:
        zip_path: the GTFS zip.
        out_dir: directory for the Parquet file and ``manifest.json``.
        feed_date: ISO date of the GTFS download.

    Returns:
        The number of rows written and the issues found.
    """
    table, issues = read_scheduled_headways(zip_path)

    out_dir.mkdir(parents=True, exist_ok=True)
    pq.write_table(
        pa.Table.from_pandas(table, schema=_SCHEMA, preserve_index=False),
        out_dir / SCHEDULED_HEADWAYS_FILE,
    )
    manifest.update(
        out_dir / manifest.FILE_NAME,
        [
            manifest.Entry(
                file=SCHEDULED_HEADWAYS_FILE,
                source=gtfs.SOURCE,
                url=gtfs.URL,
                date=feed_date,
                license=gtfs.LICENSE,
                crs=None,
                feature_count=len(table),
                input_file=zip_path.name,
            )
        ],
    )
    return BuildResult(scheduled_headways=len(table), issues=issues)
