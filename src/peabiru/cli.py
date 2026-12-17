"""The ``peabiru`` command line.

Each subcommand is registered on ``app``. Groups of commands, such as the
reference data commands under ``peabiru reference``, are added with
``app.add_typer``.
"""

import datetime as dt
import pathlib
from typing import Annotated, NoReturn

import typer

from peabiru.reference import geosampa
from peabiru.reference import gtfs
from peabiru.reference import headways
from peabiru.reference import stops

REFERENCE_DIR = pathlib.Path("data/reference")

app = typer.Typer(
    help="São Paulo buses on a map: collection, queries and export.",
    no_args_is_help=True,
)
reference_app = typer.Typer(
    help="Builds the reference layers (GTFS, GeoSampa) in EPSG:31983.",
    no_args_is_help=True,
)
app.add_typer(reference_app, name="reference")


def _not_implemented(command: str) -> NoReturn:
    typer.echo(f"peabiru {command}: not implemented yet.", err=True)
    raise typer.Exit(code=1)


@app.command()
def collect(
    duration: Annotated[
        str | None,
        typer.Option(help="How long to collect, e.g. 2h or 24h."),
    ] = None,
) -> None:
    """Polls the Olho Vivo API and writes raw, bronze and Redis."""
    _not_implemented("collect")


# Coordinates in São Paulo are negative, so "-23.5" must parse as a value.
@app.command(context_settings={"ignore_unknown_options": True})
def near(
    lat: Annotated[float, typer.Argument(help="Latitude.")],
    lon: Annotated[float, typer.Argument(help="Longitude.")],
    radius_m: Annotated[float, typer.Argument(help="Radius in meters.")],
) -> None:
    """Lists the vehicles currently within a radius of a point."""
    _not_implemented("near")


@app.command()
def export(
    collection_run_id: Annotated[str, typer.Argument(help="Collection run.")],
    destination: Annotated[
        str, typer.Argument(help="Local directory or gs:// path.")
    ],
) -> None:
    """Exports a collection run as compressed JSONL plus the GTFS."""
    _not_implemented("export")


@app.command("rebuild-bronze")
def rebuild_bronze(
    collection_run_id: Annotated[str, typer.Argument(help="Collection run.")],
) -> None:
    """Drops and rebuilds the bronze of one collection run from the raw."""
    _not_implemented("rebuild-bronze")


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
