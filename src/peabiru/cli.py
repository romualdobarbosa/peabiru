"""The ``peabiru`` command line.

Each subcommand is registered on ``app``. Groups of commands, such as the
reference data commands under ``peabiru reference``, are added with
``app.add_typer``.
"""

import datetime as dt
import logging
import pathlib
import tempfile
from typing import Annotated

import pydantic
import redis
import typer

from peabiru import config
from peabiru.collector import export
from peabiru.collector import live
from peabiru.collector import loop
from peabiru.collector import rebuild
from peabiru.gold import export as gold_export
from peabiru.gold import load
from peabiru.reference import geosampa
from peabiru.reference import gtfs
from peabiru.reference import headways
from peabiru.reference import stops
from peabiru.reference import validate
from peabiru.replay import export as replay_export
from peabiru.silver import build
from peabiru.silver import quality
from peabiru.silver import stage

REFERENCE_DIR = pathlib.Path("data/reference")
EXPORT_DIR = pathlib.Path("data/export")
SILVER_DIR = pathlib.Path("data/silver")
GOLD_DIR = pathlib.Path("data/gold")
SITE_DATA_DIR = pathlib.Path("site/public/data")

app = typer.Typer(
    help="São Paulo buses on a map: collection, queries and export.",
    no_args_is_help=True,
)
reference_app = typer.Typer(
    help="Builds the reference layers (GTFS, GeoSampa) in EPSG:31983.",
    no_args_is_help=True,
)
app.add_typer(reference_app, name="reference")


def _duration(value: str | None) -> dt.timedelta | None:
    if value is None:
        return None
    try:
        return loop.parse_duration(value)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error


@app.command()
def collect(
    duration: Annotated[
        dt.timedelta | None,
        typer.Option(
            help="How long to collect, e.g. 24h, 2h, 1m, 90s or 1h30m. "
            "Without it, runs until SIGTERM or Ctrl+C.",
            parser=_duration,
            metavar="DURATION",
        ),
    ] = None,
    run_id: Annotated[
        str | None,
        typer.Option(
            help="Collection run id. Defaults to today's date in São Paulo "
            "(YYYY-MM-DD). Reuse it to resume a run after a restart.",
        ),
    ] = None,
    resume: Annotated[
        bool,
        typer.Option(
            "--resume",
            help="Count --duration from the first snapshot of the run, so a "
            "restart finishes the same collection instead of starting the "
            "time over. Needs --run-id.",
        ),
    ] = False,
) -> None:
    """Polls the Olho Vivo API and writes raw and bronze to Mongo."""
    if resume and not run_id:
        raise typer.BadParameter(
            "--resume needs the id of the run", param_hint="--run-id"
        )
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    settings = config.Settings()
    loop.collect(
        settings,
        collection_run_id=run_id or loop.default_run_id(),
        duration=duration,
        resume=resume,
    )


# Coordinates in São Paulo are negative, so "-23.5" must parse as a value.
@app.command(context_settings={"ignore_unknown_options": True})
def near(
    lat: Annotated[float, typer.Argument(help="Latitude.")],
    lon: Annotated[float, typer.Argument(help="Longitude.")],
    radius_m: Annotated[float, typer.Argument(help="Radius in meters.")],
) -> None:
    """Lists the vehicles currently within a radius of a point."""
    settings = config.Settings()
    try:
        found = live.find_near(settings.redis_url, lat, lon, radius_m)
    except redis.RedisError as error:
        typer.echo(f"Redis not reachable: {error}", err=True)
        raise typer.Exit(code=1) from error
    if not found:
        typer.echo(f"No vehicles within {radius_m:g} m.")
        return
    typer.echo(f"{'vehicle':<10} {'route':<10} {'distance_m':>10}")
    for vehicle in found:
        typer.echo(
            f"{vehicle.vehicle_id:<10} {vehicle.route:<10}"
            f" {vehicle.distance_m:>10.0f}"
        )


@app.command("export")
def export_command(
    collection_run_id: Annotated[str, typer.Argument(help="Collection run.")],
    destination: Annotated[
        str,
        typer.Argument(
            help="Local directory; the export goes in <destination>/<run_id>. "
            "gs:// is not supported yet."
        ),
    ],
    gtfs_dir: Annotated[
        pathlib.Path, typer.Option(help="Where the GTFS zips of each day are.")
    ] = export.GTFS_DIR,
) -> None:
    """Exports a collection run as compressed JSONL plus the GTFS."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        result = export.export(
            config.Settings(),
            collection_run_id,
            destination,
            gtfs_dir=gtfs_dir,
        )
    except (
        export.UnsupportedDestinationError,
        export.NoRawSnapshotsError,
        FileExistsError,
    ) as error:
        typer.echo(f"peabiru export: {error}.", err=True)
        raise typer.Exit(code=1) from error
    counts = "\n".join(f"  {n} {name}" for name, n in result.counts.items())
    typer.echo(
        f"Exported collection run {collection_run_id} to {result.directory}:"
        f"\n{counts}"
    )
    if result.gtfs_missing:
        typer.echo(
            f"Warning: no GTFS at {result.gtfs_missing}; the export has none "
            "(recorded in the manifest).",
            err=True,
        )


@app.command("rebuild-bronze")
def rebuild_bronze(
    collection_run_id: Annotated[str, typer.Argument(help="Collection run.")],
) -> None:
    """Drops and rebuilds the bronze of one collection run from the raw."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        result = rebuild.rebuild(config.Settings(), collection_run_id)
    except rebuild.NoRawSnapshotsError as error:
        typer.echo(f"peabiru rebuild-bronze: {error}.", err=True)
        raise typer.Exit(code=1) from error
    typer.echo(
        f"Rebuilt bronze of collection run {collection_run_id}:\n"
        f"  {result.raw_snapshots} raw snapshots read\n"
        f"  {result.readings_deleted} readings deleted\n"
        f"  {result.readings_inserted} readings written\n"
        f"  {result.readings_unchanged} readings unchanged\n"
        f"  {result.schema_failures} schema failures\n"
        f"  {result.conflicts} conflicts (first value kept)\n"
        f"  {result.raw_predictions} raw predictions read\n"
        f"  {result.predictions_deleted} predictions deleted\n"
        f"  {result.predictions_inserted} predictions written\n"
        f"  {result.predictions_unchanged} predictions unchanged\n"
        f"  {result.prediction_schema_failures} prediction schema failures\n"
        f"  {result.prediction_conflicts} prediction conflicts"
        " (first value kept)"
    )


@app.command()
def silver(
    export_dir: Annotated[
        pathlib.Path,
        typer.Argument(
            help="Export of a collection run, "
            "e.g. data/export/amostra-2026-12-18.",
            exists=True,
            file_okay=False,
        ),
    ],
    reference_dir: Annotated[
        pathlib.Path, typer.Option(help="Where the reference layers are.")
    ] = REFERENCE_DIR,
    out_dir: Annotated[
        pathlib.Path,
        typer.Option(
            help="Local directory; the files go in <out_dir>/<run_id>."
        ),
    ] = SILVER_DIR,
) -> None:
    """Builds the silver of an exported collection run.

    Exits with code 1 if the rate of a quarantine reason is above its limit.
    The files then go in <out_dir>/<run_id>.rejected.
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        result = build.build(export_dir, reference_dir, out_dir)
    except (build.BuildError, stage.StageError, OSError) as error:
        typer.echo(f"peabiru silver: {error}.", err=True)
        raise typer.Exit(code=1) from error
    report = result.report
    readings = report["readings"]
    reasons = "".join(
        f"    {entry['count']} {reason} ({entry['rate']:.3%})\n"
        for reason, entry in report["quarantine"].items()
    )
    typer.echo(
        f"Wrote the silver of collection run {report['collection_run_id']} "
        f"to {result.directory}:\n"
        f"  {readings['total']} readings\n"
        f"  {readings['valid']} valid\n"
        f"  {readings['quarantined']} in quarantine\n{reasons}"
        f"  {report['trips']['total']} trips\n"
        f"  {report['jumps']['total']} jumps\n"
        f"  {report['predictions']['total']} predictions"
    )
    _fail_on(quality.failures(report))


def _route_list(value: str | None) -> list[str] | None:
    if value is None:
        return None
    routes = [route.strip() for route in value.split(",") if route.strip()]
    if not routes:
        # Loading everything instead would spend storage for good.
        raise typer.BadParameter("give at least one route, e.g. 6450-10")
    return routes


@app.command("load")
def load_command(
    silver_dir: Annotated[
        pathlib.Path,
        typer.Argument(
            help="Silver of a collection run, "
            "e.g. data/silver/amostra-2026-12-18.",
            exists=True,
            file_okay=False,
        ),
    ],
    routes: Annotated[
        str | None,
        typer.Option(
            help="Only these routes, separated by commas, "
            "e.g. 6450-10,172R-10. Without it, loads all of them.",
        ),
    ] = None,
    reference_dir: Annotated[
        pathlib.Path, typer.Option(help="Where the reference layers are.")
    ] = REFERENCE_DIR,
) -> None:
    """Loads the silver of a collection run into BigQuery.

    Replaces the tables of a previous load of the same run. Shows the
    estimated size first, and sends nothing if it is above LOAD_MAX_GB.
    """
    wanted = _route_list(routes)
    try:
        settings = config.GoldSettings()
    except pydantic.ValidationError as error:
        problems = "; ".join(
            f"{str(item['loc'][0]).upper()}: {item['msg']}"
            for item in error.errors(include_input=False)
        )
        typer.echo(f"peabiru load: {problems}.", err=True)
        raise typer.Exit(code=1) from error
    try:
        with tempfile.TemporaryDirectory(prefix="peabiru-load-") as work_dir:
            prepared = load.prepare(
                silver_dir, reference_dir, pathlib.Path(work_dir), routes=wanted
            )
            typer.echo(f"Estimated size of {prepared.dataset}:")
            for table in prepared.tables:
                _echo_table(table.name, table.rows, table.estimated_bytes)
            typer.echo(f"  total {prepared.estimated_bytes} bytes")
            load.check_size(prepared, settings.load_max_gb)
            loaded = load.send(prepared, settings.gcp_project)
    except (load.LoadError, OSError) as error:
        typer.echo(f"peabiru load: {error}.", err=True)
        raise typer.Exit(code=1) from error
    typer.echo("Loaded, with the size measured by BigQuery:")
    for table in loaded:
        _echo_table(table.name, table.rows, table.size_bytes)
    typer.echo(f"  total {sum(table.size_bytes for table in loaded)} bytes")


@app.command("export-gold")
def export_gold_command(
    run_id: Annotated[
        str, typer.Argument(help="Collection run, e.g. amostra-2026-12-18.")
    ],
    out_dir: Annotated[
        pathlib.Path,
        typer.Option(
            help="Local directory; the files go in <out_dir>/<run_id>."
        ),
    ] = GOLD_DIR,
    export_dir: Annotated[
        pathlib.Path,
        typer.Option(
            help="Where `peabiru export` wrote the run; its manifest gives "
            "the window of the collection."
        ),
    ] = EXPORT_DIR,
) -> None:
    """Exports the gold tables of a collection run to Parquet.

    Reads the tables built by dbt in BigQuery, without running a query, and
    replaces a previous export of the same run only when every table is
    written.
    """
    try:
        settings = config.GoldSettings()
    except pydantic.ValidationError as error:
        problems = "; ".join(
            f"{str(item['loc'][0]).upper()}: {item['msg']}"
            for item in error.errors(include_input=False)
        )
        typer.echo(f"peabiru export-gold: {problems}.", err=True)
        raise typer.Exit(code=1) from error
    try:
        result = gold_export.export_gold(
            run_id, settings.gcp_project, out_dir, export_dir
        )
    except (gold_export.ExportError, OSError) as error:
        typer.echo(f"peabiru export-gold: {error}.", err=True)
        raise typer.Exit(code=1) from error
    typer.echo(f"Exported {result.dataset} to {result.directory}:")
    for table in result.tables:
        _echo_table(table.name, table.rows, table.size_bytes)
    typer.echo(
        f"  total {sum(table.size_bytes for table in result.tables)} bytes"
    )


@app.command("export-replay")
def export_replay_command(
    run_id: Annotated[
        str, typer.Argument(help="Collection run, e.g. amostra-2026-12-18.")
    ],
    gold_dir: Annotated[
        pathlib.Path,
        typer.Option(help="Where the gold is, in <gold_dir>/<run_id>."),
    ] = GOLD_DIR,
    out_dir: Annotated[
        pathlib.Path,
        typer.Option(
            help="Local directory; the files go in <out_dir>/<run_id>."
        ),
    ] = SITE_DATA_DIR,
) -> None:
    """Exports the gold of a collection run to the files of the site.

    Replaces a previous export of the same run only when every file is
    written.
    """
    try:
        result = replay_export.export_replay(run_id, gold_dir, out_dir)
    except (ValueError, OSError) as error:
        typer.echo(f"peabiru export-replay: {error}.", err=True)
        raise typer.Exit(code=1) from error
    typer.echo(f"Exported the replay of {run_id} to {result.directory}:")
    files = result.manifest["files"]
    for file in files:
        typer.echo(f"  {file['file']:<24} {file['size_bytes']:>14} bytes")
    typer.echo(f"  total {sum(file['size_bytes'] for file in files)} bytes")


def _echo_table(name: str, rows: int, size_bytes: int) -> None:
    typer.echo(f"  {name:<24} {rows:>10} rows {size_bytes:>14} bytes")


def _fail_on(failures: list[str]) -> None:
    """Prints the failed checks and exits with code 1, if there are any."""
    if failures:
        typer.echo(f"{len(failures)} checks failed:", err=True)
        for failure in failures:
            typer.echo(f"  {failure}", err=True)
        raise typer.Exit(code=1)


def _iso_date(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        return dt.date.fromisoformat(value).isoformat()
    except ValueError as error:
        raise typer.BadParameter("use YYYY-MM-DD") from error


@reference_app.command("gtfs")
def reference_gtfs(
    zip_path: Annotated[
        pathlib.Path,
        typer.Argument(
            help="GTFS zip, e.g. data/raw/gtfs/2026-12-17.zip.",
            exists=True,
            dir_okay=False,
        ),
    ],
    out_dir: Annotated[
        pathlib.Path, typer.Option(help="Where to write the files.")
    ] = REFERENCE_DIR,
    date: Annotated[
        str | None,
        typer.Option(
            help="Download date of the GTFS (YYYY-MM-DD). "
            "Defaults to the date in the zip name.",
            callback=_iso_date,
        ),
    ] = None,
) -> None:
    """Writes shapes, route directions, stops and headways from a GTFS zip."""
    feed_date = date or gtfs.feed_date_from_path(zip_path)
    if feed_date is None:
        raise typer.BadParameter(
            f"no date in {zip_path.name}", param_hint="--date"
        )
    result = gtfs.build(zip_path, out_dir, feed_date=feed_date)
    typer.echo(
        f"Wrote {result.shapes} shapes and "
        f"{result.route_directions} route directions to {out_dir}."
    )
    stops_result = stops.build(zip_path, out_dir, feed_date=feed_date)
    typer.echo(f"Wrote {stops_result.stops} stops.")
    headway_result = headways.build(zip_path, out_dir, feed_date=feed_date)
    typer.echo(f"Wrote {headway_result.scheduled_headways} scheduled headways.")
    issues = result.issues + stops_result.issues + headway_result.issues
    if issues:
        typer.echo(f"{len(issues)} issues:")
        for issue in issues:
            typer.echo(f"  {issue}")
    _fail_on(validate.check_gtfs_output(out_dir))


@reference_app.command("geosampa")
def reference_geosampa(
    out_dir: Annotated[
        pathlib.Path, typer.Option(help="Where to write the files.")
    ] = REFERENCE_DIR,
    date: Annotated[
        str | None,
        typer.Option(
            help="Download date to record (YYYY-MM-DD). Defaults to today.",
            callback=_iso_date,
        ),
    ] = None,
) -> None:
    """Downloads corridors, subprefectures and districts from GeoSampa."""
    download_date = dt.date.fromisoformat(date) if date else dt.date.today()
    result = geosampa.build(out_dir, download_date=download_date)
    typer.echo(
        f"Wrote {result.corridors} corridors, "
        f"{result.subprefectures} subprefectures, "
        f"{result.districts} districts and the city boundary to {out_dir}."
    )
    _fail_on(validate.check_geosampa_output(out_dir))
