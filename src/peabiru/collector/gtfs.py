"""Checks the GTFS zip of the day when a collection run starts (ADR 0011).

The SPTrans developer site only serves the GTFS to a logged-in user, so the
collector does not download it: the zip is downloaded by hand right before
the run and copied to ``data/raw/gtfs/<date>.zip``, where ``<date>`` is the
São Paulo date when the run starts (the same rule as
``loop.default_run_id``).

``check_day`` looks for that file and checks it is a readable GTFS: a valid
zip with the ``REQUIRED_FILES`` at its root. A missing or broken zip is a
warning in the log and in the returned ``GtfsCheck``, never an error:
positions cannot be fetched again later, the GTFS can.

Only the zip directory is read, not the tables, so the check is quick even
on the full feed and needs nothing beyond the standard library.
"""

import dataclasses
import datetime as dt
import logging
import pathlib
import zipfile

from peabiru.collector import explode

GTFS_DIR = pathlib.Path("data/raw/gtfs")
"""Where the GTFS zip of each day is kept (ADR 0011)."""

DOWNLOAD_URL = "https://www.sptrans.com.br/desenvolvedores/"
"""SPTrans developer site, where the GTFS is downloaded after logging in."""

REQUIRED_FILES = (
    "routes.txt",
    "trips.txt",
    "stop_times.txt",
    "stops.txt",
    "shapes.txt",
)
"""Tables the reference layers read from the GTFS; all must be in the zip."""

logger = logging.getLogger(__name__)


@dataclasses.dataclass(frozen=True)
class GtfsCheck:
    """The result of checking the GTFS zip of the day.

    Attributes:
        path: Where the zip was expected.
        problem: Why it cannot be used, or None when it is a readable GTFS.
    """

    path: pathlib.Path
    problem: str | None

    @property
    def ok(self) -> bool:
        """True when the zip exists and has every required file."""
        return self.problem is None


def zip_path(gtfs_dir: pathlib.Path, *, now: dt.datetime) -> pathlib.Path:
    """Where the GTFS zip of the day of ``now`` should be.

    Args:
        gtfs_dir: Directory with the GTFS zip of each day.
        now: Current time, aware.

    Returns:
        ``gtfs_dir/<YYYY-MM-DD>.zip``, with the São Paulo date of ``now``.
    """
    day = now.astimezone(explode.SAO_PAULO).date()
    return gtfs_dir / f"{day.isoformat()}.zip"


def check_zip(path: pathlib.Path) -> GtfsCheck:
    """Checks that ``path`` is a zip with every file in ``REQUIRED_FILES``.

    Args:
        path: The GTFS zip.

    Returns:
        The check, with the problem found, if any.
    """
    if not path.is_file():
        return GtfsCheck(path, "file not found")
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
    except (zipfile.BadZipFile, OSError):
        return GtfsCheck(path, "not a valid zip file")
    missing = sorted(set(REQUIRED_FILES) - names)
    if missing:
        return GtfsCheck(path, f"missing {', '.join(missing)}")
    return GtfsCheck(path, None)


def check_day(
    gtfs_dir: pathlib.Path = GTFS_DIR, *, now: dt.datetime | None = None
) -> GtfsCheck:
    """Checks the GTFS zip of the day and logs the result.

    Logs a warning, never raises, when the zip is missing or unreadable, so
    the collection goes on.

    Args:
        gtfs_dir: Directory with the GTFS zip of each day.
        now: Current time, aware. Defaults to the system clock.

    Returns:
        The check of the zip of the day.
    """
    result = check_zip(zip_path(gtfs_dir, now=now or dt.datetime.now(dt.UTC)))
    if result.ok:
        logger.info("GTFS of the day found at %s", result.path)
    else:
        logger.warning(
            "GTFS of the day not usable: expected %s (%s). The collector does "
            "not download it: download the GTFS by hand from %s (login "
            "required) and copy it there. Collecting without it.",
            result.path,
            result.problem,
            DOWNLOAD_URL,
        )
    return result
