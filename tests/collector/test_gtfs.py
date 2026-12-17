"""Tests for the check of the day's GTFS zip at the start of a collection."""

import datetime as dt
import logging
import pathlib
import zipfile

import pytest

from peabiru import config
from peabiru.collector import gtfs
from peabiru.collector import loop

# 01:30 UTC on Dec 18 is still Dec 17 in São Paulo (UTC-3).
NOW = dt.datetime(2026, 12, 18, 1, 30, tzinfo=dt.UTC)
DAY_ZIP = "2026-12-17.zip"


def _write_zip(path: pathlib.Path, names: tuple[str, ...]) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for name in names:
            archive.writestr(name, "header\n")


def test_zip_path_uses_the_sao_paulo_date(tmp_path: pathlib.Path) -> None:
    assert gtfs.zip_path(tmp_path, now=NOW) == tmp_path / DAY_ZIP


def test_complete_zip_passes(tmp_path: pathlib.Path) -> None:
    _write_zip(tmp_path / DAY_ZIP, (*gtfs.REQUIRED_FILES, "agency.txt"))

    result = gtfs.check_day(tmp_path, now=NOW)

    assert result == gtfs.GtfsCheck(path=tmp_path / DAY_ZIP, problem=None)
    assert result.ok


def test_required_files_are_the_ones_the_reference_module_reads() -> None:
    assert set(gtfs.REQUIRED_FILES) == {
        "routes.txt",
        "trips.txt",
        "stop_times.txt",
        "stops.txt",
        "shapes.txt",
    }


def test_missing_zip_warns_with_expected_path_and_manual_download(
    tmp_path: pathlib.Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=gtfs.__name__):
        result = gtfs.check_day(tmp_path, now=NOW)

    assert not result.ok
    assert result.problem == "file not found"
    [record] = caplog.records
    assert record.levelno == logging.WARNING
    assert str(tmp_path / DAY_ZIP) in record.getMessage()
    assert "by hand" in record.getMessage()
    assert gtfs.DOWNLOAD_URL in record.getMessage()


def test_file_that_is_not_a_zip_is_invalid(tmp_path: pathlib.Path) -> None:
    (tmp_path / DAY_ZIP).write_text("<html>login</html>")

    result = gtfs.check_day(tmp_path, now=NOW)

    assert result.problem == "not a valid zip file"


def test_zip_missing_required_files_names_them(tmp_path: pathlib.Path) -> None:
    _write_zip(tmp_path / DAY_ZIP, ("routes.txt", "trips.txt", "stops.txt"))

    result = gtfs.check_day(tmp_path, now=NOW)

    assert result.problem == "missing shapes.txt, stop_times.txt"


def test_files_inside_a_subfolder_do_not_count(tmp_path: pathlib.Path) -> None:
    _write_zip(
        tmp_path / DAY_ZIP, tuple(f"gtfs/{n}" for n in gtfs.REQUIRED_FILES)
    )

    result = gtfs.check_day(tmp_path, now=NOW)

    assert not result.ok
    assert result.problem is not None
    assert result.problem.startswith("missing ")


def test_directory_named_like_the_zip_is_not_found(
    tmp_path: pathlib.Path,
) -> None:
    (tmp_path / DAY_ZIP).mkdir()

    assert gtfs.check_day(tmp_path, now=NOW).problem == "file not found"


def test_valid_zip_logs_info_not_warning(
    tmp_path: pathlib.Path, caplog: pytest.LogCaptureFixture
) -> None:
    _write_zip(tmp_path / DAY_ZIP, gtfs.REQUIRED_FILES)

    with caplog.at_level(logging.INFO, logger=gtfs.__name__):
        gtfs.check_day(tmp_path, now=NOW)

    assert [r.levelno for r in caplog.records] == [logging.INFO]


# Wiring in ``loop.collect``.


def test_collect_warns_about_missing_gtfs_and_still_collects(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SPTRANS_TOKEN", "fake-token-0123456789abcdef")
    ran: list[dt.timedelta | None] = []

    class FakeCollector:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        def request_stop(self) -> None:
            pass

        def run(self, duration: dt.timedelta | None) -> int:
            ran.append(duration)
            return 0

    monkeypatch.setattr(loop, "Collector", FakeCollector)

    with caplog.at_level(logging.WARNING, logger=gtfs.__name__):
        loop.collect(config.Settings(), collection_run_id="run", duration=None)

    assert ran == [None]
    [record] = caplog.records
    assert str(gtfs.GTFS_DIR) in record.getMessage()
