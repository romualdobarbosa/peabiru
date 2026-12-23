"""Exports the gold of a collection run to the files of the static site.

``peabiru export-replay <run_id>`` reads ``data/gold/<run_id>/`` and writes
``site/public/data/<run_id>/`` (docs/spec/SPEC-replay-web.md):

- ``trips-HH.bin.gz``: the trips of each hour of the day in São Paulo, in the
  format of ``peabiru.replay.binary``. Every hour that the run touches has a
  file, even without trips.
- ``indicators.json``: ``peabiru.replay.indicators``.
- ``statistics.json``: ``peabiru.replay.statistics``.
- ``reference.json``: ``peabiru.replay.reference``.
- ``routes.json``: every route direction of the gold, sorted by route and
  direction. The binary files refer to them by position, from zero. The
  ``headsign`` is null where the gold has none, and has its case and spaces
  fixed by ``peabiru.replay.names``.
- ``manifest.json``: what the browser needs to open the others, and where they
  came from.

Only the gold. The window of the run comes from the manifest of the gold, and
the corridors from its ``corridors.parquet``. Nothing else is read.

Manifest. ``time_origin`` is the start of the window without the fraction of
the second: the zero of every time in seconds. Each hour has its
``intervals``, in seconds since then, end not included. A run of 24 h has two
in the hour in which it began. ``source`` has the manifest of the gold, whose
hashes are checked against the tables read, and its own hash. Only
``generated_at`` changes between two exports of the same gold.

Complete or absent. As in ``peabiru.gold.export``, everything is written to
``<run_id>.partial`` and renamed at the end, so a folder with the name of the
run always has every file and its manifest.
"""

import dataclasses
import datetime as dt
import json
import pathlib
import shutil
from typing import Any

import pandas as pd

from peabiru.collector import explode
from peabiru.gold import export as gold_export
from peabiru.gold import load
from peabiru.replay import binary
from peabiru.replay import indicators
from peabiru.replay import names
from peabiru.replay import reference
from peabiru.replay import shapes
from peabiru.replay import statistics
from peabiru.replay import trips as trips_lib
from peabiru.silver import build

MANIFEST_FILE = "manifest.json"
ROUTES_FILE = "routes.json"
INDICATORS_FILE = "indicators.json"
STATISTICS_FILE = "statistics.json"
REFERENCE_FILE = "reference.json"

_TRIPS_TABLE = "replay_trips"
_ROUTES_TABLE = "route_directions"
_CORRIDORS_TABLE = "corridors"
_TABLES = (
    _TRIPS_TABLE,
    _ROUTES_TABLE,
    "route_speed_hourly",
    "corridor_speed_hourly",
    "route_wait_hourly",
    "headways",
    _CORRIDORS_TABLE,
)


class ExportError(ValueError):
    """The replay cannot be exported."""


@dataclasses.dataclass(frozen=True)
class ExportResult:
    """What ``export_replay`` wrote.

    Attributes:
        directory: The folder of the run.
        manifest: The content of its ``manifest.json``.
    """

    directory: pathlib.Path
    manifest: dict[str, Any]


def export_replay(
    run_id: str,
    gold_dir: pathlib.Path,
    out_dir: pathlib.Path,
    *,
    now: dt.datetime | None = None,
) -> ExportResult:
    """Writes the files of the site for a collection run.

    Args:
        run_id: The collection run id, which names both folders.
        gold_dir: Where the folder that ``peabiru export-gold`` wrote is.
        out_dir: Where to create the folder of the run.
        now: When the export happens, for the manifest; the current time if
            None.

    Returns:
        What was written.

    Raises:
        ValueError: If the run id or the window is wrong, the gold does not
            match its manifest or lacks something, or a point is outside the
            box. It is an ``ExportError`` when found here.
        OSError: If a file is missing or writing fails.

        For any of them, nothing new is left in ``out_dir`` and a previous
        export stays as it was.
    """
    _check_run_id(run_id)
    source_dir = gold_dir / run_id
    source = _check_gold(source_dir, run_id)
    window_start, window_end = _read_window(source["manifest"])
    generated_at = gold_export._iso(now or dt.datetime.now(dt.UTC))
    origin = window_start.replace(microsecond=0)

    directory = out_dir / run_id
    partial = out_dir / f"{run_id}{build._PARTIAL}"
    build._recover(directory)
    if partial.exists():
        shutil.rmtree(partial)
    try:
        partial.mkdir(parents=True)
        files = _write_trips(
            source_dir, partial, origin, window_start, window_end
        )
        indicators.write_indicators(
            source_dir, window_start, window_end, partial / INDICATORS_FILE
        )
        statistics.write_statistics(
            source_dir, window_start, window_end, partial / STATISTICS_FILE
        )
        reference.write_reference(
            source_dir / f"{_CORRIDORS_TABLE}.parquet", partial / REFERENCE_FILE
        )
        files += [
            _describe(partial / name)
            for name in (
                INDICATORS_FILE,
                REFERENCE_FILE,
                ROUTES_FILE,
                STATISTICS_FILE,
            )
        ]
        manifest = {
            "run_id": run_id,
            "generated_at": generated_at,
            "window": {
                "start": gold_export._iso(window_start),
                "end": gold_export._iso(window_end),
            },
            "time_zone": explode.SAO_PAULO.tzname(None),
            "time_origin": gold_export._iso(origin),
            "bounds": dataclasses.asdict(binary.SAO_PAULO),
            "files": files,
            "source": source,
        }
        _write_json(partial / MANIFEST_FILE, manifest)
        build._replace(partial, directory)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    return ExportResult(directory=directory, manifest=manifest)


def _check_run_id(run_id: str) -> None:
    """Makes sure that the id is a plain folder name."""
    try:
        load.dataset_name(run_id)
    except load.LoadError as error:
        raise ExportError(str(error)) from error
    if not run_id:
        raise ExportError("the run id is empty")


def _read_window(gold_manifest: dict[str, Any]) -> list[dt.datetime]:
    """Returns when the run began and ended."""
    try:
        texts = [gold_manifest["window"][name] for name in ("start", "end")]
    except KeyError as error:
        raise ExportError(
            "the manifest of the gold has no window with start and end; run "
            "`peabiru export-gold` again"
        ) from error
    try:
        start, end = (dt.datetime.fromisoformat(text) for text in texts)
    except ValueError as error:
        raise ExportError(
            f"the window of the gold is wrong: {error}"
        ) from error
    if start.tzinfo is None or end.tzinfo is None:
        raise ExportError("the window of the gold needs a time zone")
    if start >= end:
        raise ExportError(
            f"the window of the gold ends at {end}, not after it begins, at "
            f"{start}"
        )
    return [start, end]


def _check_gold(directory: pathlib.Path, run_id: str) -> dict[str, Any]:
    """Checks the tables that the replay reads, and returns their origin."""
    manifest = gold_export.read_manifest(directory)
    if manifest["run_id"] != run_id:
        raise ExportError(
            f"{directory} has the gold of {manifest['run_id']}, not of {run_id}"
        )
    for name in _TABLES:
        entry = manifest["tables"].get(name)
        if entry is None:
            raise ExportError(
                f"the manifest of {directory} has no {name}; run "
                "`peabiru export-gold` again"
            )
        if gold_export._sha256(directory / entry["file"]) != entry["sha256"]:
            raise ExportError(
                f"{entry['file']} is not the file that the manifest of "
                f"{directory} describes; run `peabiru export-gold` again"
            )
    path = directory / gold_export.MANIFEST_FILE
    return {"sha256": gold_export._sha256(path), "manifest": manifest}


def _write_trips(
    gold_dir: pathlib.Path,
    out_dir: pathlib.Path,
    origin: dt.datetime,
    window_start: dt.datetime,
    window_end: dt.datetime,
) -> list[dict[str, Any]]:
    """Writes the routes and the hours, and describes the hours."""
    routes = _read_routes(gold_dir / f"{_ROUTES_TABLE}.parquet")
    _write_routes(routes, out_dir / ROUTES_FILE)

    end = trips_lib.seconds_since(origin, window_end)
    trips = trips_lib.read_trips(
        gold_dir / f"{_TRIPS_TABLE}.parquet", routes, origin
    )
    trips = shapes.follow_shapes(trips, shapes.read_shapes(routes))
    trips = trips_lib.cut_window(
        trips, trips_lib.seconds_since(origin, window_start), end
    )
    if not len(trips.seconds):
        raise ExportError(
            f"{_TRIPS_TABLE} has no point from {window_start} to {window_end}"
        )
    trips = trips_lib.mark_terminals(trips, routes["length_m"].to_numpy())

    files = []
    for hour, parts in trips_lib.hour_parts(origin, end).items():
        in_hour = trips_lib.join(
            [trips_lib.cut_part(trips, *part) for part in parts]
        )
        path = out_dir / f"trips-{hour:02d}.bin.gz"
        path.write_bytes(binary.encode(in_hour, binary.SAO_PAULO))
        files.append(
            _describe(path)
            | {
                "hour": hour,
                "intervals": [
                    {"start_secs": start, "end_secs": stop}
                    for start, stop in parts
                ],
                "trips": len(in_hour.route_index),
                "points": len(in_hour.seconds),
            }
        )
    return files


def _read_routes(path: pathlib.Path) -> pd.DataFrame:
    """Returns the route directions in the order of ``routes.json``."""
    key = ["route_id", "direction_id"]
    columns = [*key, "length_m", "headsign", *shapes.COLUMNS]
    table = trips_lib.read_columns(path, columns)
    return table.to_pandas().sort_values(key, ignore_index=True)


def _write_routes(routes: pd.DataFrame, path: pathlib.Path) -> None:
    rows = zip(
        routes["route_id"],
        routes["direction_id"],
        routes["headsign"],
        strict=True,
    )
    entries = [
        {
            "route_id": route_id,
            "direction_id": int(direction_id),
            "headsign": None
            if pd.isna(headsign)
            else names.tidy_name(headsign),
        }
        for route_id, direction_id, headsign in rows
    ]
    _write_json(path, {"routes": entries}, indent=None)


def _write_json(
    path: pathlib.Path, content: dict[str, Any], indent: int | None = 2
) -> None:
    text = json.dumps(
        content,
        allow_nan=False,
        ensure_ascii=False,
        indent=indent,
        separators=None if indent else (",", ":"),
    )
    path.write_text(text + "\n", encoding="utf-8")


def _describe(path: pathlib.Path) -> dict[str, Any]:
    return {
        "file": path.name,
        "size_bytes": path.stat().st_size,
        "sha256": gold_export._sha256(path),
    }
