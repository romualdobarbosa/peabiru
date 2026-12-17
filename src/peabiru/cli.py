"""The ``peabiru`` command line.

Each subcommand is registered on ``app``. Groups of commands (such as the
reference data commands) can be added later with ``app.add_typer``.
"""

from typing import Annotated, NoReturn

import typer

app = typer.Typer(
    help="São Paulo buses on a map: collection, queries and export.",
    no_args_is_help=True,
)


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
