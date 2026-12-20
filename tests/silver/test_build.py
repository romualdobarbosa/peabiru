"""The silver command, from a small export of real readings to its outputs.

``tests/fixtures/export_mini/`` has an export and the reference layers it
needs. It comes from the run ``amostra-2026-12-18``, with every reading of 9
vehicles, as the collector wrote them:

- ``36348``: an ordinary route, with a jump that returns.
- ``16141`` and ``78740``: the only vehicles of two routes with a single GTFS
  direction, enough to cut both. ``78740`` runs along a corridor and has 6
  readings off route.
- ``72256``: a route with a single GTFS direction and too few readings.
- ``61369`` and ``64758``: routes that are not in the GTFS; the second also
  runs on one that is.
- ``68338`` and ``68595``: jumps, and two routes in one vehicle.
- ``73377``: 26 readings outside the city, and a jump.

What is not original:

- Only the first and the last raw snapshot are there, without the other
  vehicles, so ``content_hash`` is the one of the whole snapshot.
- The sample has no predictions. The ones here are an answer of the run
  ``teste-previsoes-2026-12-18``, an hour later, with the run id replaced. No
  reading has their route, ``8010-10``.
- The manifest says that the GTFS was missing, instead of carrying 14 MB. It
  has no sha256 either, because no fixture may hold something shaped like a
  token (``tests/collector/test_token_leak.py``). ``_edit_export`` adds them.
- The layers only have the routes and the districts in use, the corridors near
  them, and a metro line that must not go on. Districts and city boundary are
  simplified to 10 m.

With so few vehicles, the quarantine rates are far above the limits, so most
tests raise them (``lenient``).
"""

from collections.abc import Callable
import gzip
import hashlib
import json
import pathlib
import shutil
from typing import Any

import duckdb
import geopandas as gpd
import pandas as pd
import pyarrow.parquet as pq
import pytest
import typer.testing

from peabiru import cli
from peabiru.silver import build
from peabiru.silver import direction
from peabiru.silver import quality
from peabiru.silver import settings
from peabiru.silver import split

MINI = pathlib.Path(__file__).parents[1] / "fixtures" / "export_mini"
STORED_EXPORT = MINI / "export"
REFERENCE = MINI / "reference"
RUN_ID = "amostra-2026-12-18"

GEOMETRY_TYPES = {
    "readings.parquet": "Point",
    "quarantine.parquet": "Point",
    "split_points.parquet": "Point",
    "route_directions.parquet": "LineString",
    "stops.parquet": "Point",
}
TABLES = [*GEOMETRY_TYPES, "trips.parquet", "jumps.parquet"]
TABLES.append("predictions.parquet")
OUTPUTS = {*TABLES, "quality_report.json"}


def _accept_any_rate(patch: pytest.MonkeyPatch) -> None:
    patch.setattr(
        settings, "QUARANTINE_MAX_RATE", dict.fromkeys(quality.REASONS, 1.0)
    )


@pytest.fixture
def lenient(monkeypatch):
    _accept_any_rate(monkeypatch)


@pytest.fixture(scope="module")
def mini_export(tmp_path_factory) -> pathlib.Path:
    """The export as ``peabiru export`` leaves it, with every sha256."""
    return _edit_export(tmp_path_factory.mktemp("mini"))


@pytest.fixture(scope="module")
def silver_dir(tmp_path_factory, mini_export) -> pathlib.Path:
    """The outputs for the export, with any quarantine rate accepted."""
    out_dir = tmp_path_factory.mktemp("silver")
    with pytest.MonkeyPatch.context() as patch:
        _accept_any_rate(patch)
        return build.build(mini_export, REFERENCE, out_dir).directory


@pytest.fixture(scope="module")
def con() -> duckdb.DuckDBPyConnection:
    connection = duckdb.connect()
    try:
        connection.execute("LOAD spatial")
    except duckdb.Error:
        try:
            connection.execute("INSTALL spatial")
            connection.execute("LOAD spatial")
        except duckdb.Error as error:
            pytest.skip(f"DuckDB spatial extension unavailable: {error}")
    yield connection
    connection.close()


def _documents() -> list[dict[str, Any]]:
    with gzip.open(
        STORED_EXPORT / "readings.jsonl.gz", "rt", encoding="utf-8"
    ) as f:
        return [json.loads(line) for line in f]


def _edit_export(
    root: pathlib.Path,
    *,
    readings: Callable[[dict[str, Any]], bool] | None = None,
    run_id: str = RUN_ID,
) -> pathlib.Path:
    """Completes a copy of the export, with its readings changed or not.

    ``readings`` gets each one. It may change the document, and returns
    whether to keep it.
    """
    directory = root / "export"
    shutil.copytree(STORED_EXPORT, directory)
    path = directory / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["collection_run_id"] = run_id
    if readings:
        documents = [d for d in _documents() if readings(d)]
        lines = "".join(json.dumps(d) + "\n" for d in documents)
        content = gzip.compress(lines.encode(), mtime=0)
        (directory / "readings.jsonl.gz").write_bytes(content)
        manifest["files"]["readings.jsonl.gz"]["count"] = len(documents)
    for name, entry in manifest["files"].items():
        content = (directory / name).read_bytes()
        entry["sha256"] = hashlib.sha256(content).hexdigest()
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return directory


def _contents(directory: pathlib.Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in directory.iterdir()}


def _run(*args: str | pathlib.Path) -> typer.testing.Result:
    return typer.testing.CliRunner().invoke(
        cli.app, ["silver", *(str(arg) for arg in args)]
    )


def test_command_writes_every_output(mini_export, tmp_path, lenient):
    result = _run(
        mini_export, "--reference-dir", REFERENCE, "--out-dir", tmp_path / "out"
    )

    assert result.exit_code == 0, result.output
    assert str(tmp_path / "out" / RUN_ID) in result.output
    assert "598 readings" in result.output
    assert {path.name for path in (tmp_path / "out").iterdir()} == {RUN_ID}
    written = {path.name for path in (tmp_path / "out" / RUN_ID).iterdir()}
    assert written == OUTPUTS


def test_every_reading_is_in_one_of_the_two_files(silver_dir):
    valid = pd.read_parquet(silver_dir / "readings.parquet")
    refused = pd.read_parquet(silver_dir / "quarantine.parquet")

    ids = [*valid["reading_id"], *refused["reading_id"]]
    assert len(ids) == len(set(ids))
    assert set(ids) == {document["_id"] for document in _documents()}


def test_quarantine_of_the_real_readings(silver_dir):
    refused = gpd.read_parquet(silver_dir / "quarantine.parquet")

    counts = refused.groupby(["reason", "vehicle_id"]).size().to_dict()
    assert counts == {
        ("route_not_in_gtfs", "61369"): 11,
        ("route_not_in_gtfs", "64758"): 59,
        ("off_route", "78740"): 6,
        ("impossible_jump", "36348"): 1,
        ("impossible_jump", "68338"): 1,
        ("impossible_jump", "68595"): 4,
        ("impossible_jump", "73377"): 1,
    }
    off_route = refused[refused["reason"] == "off_route"]
    assert (off_route["distance_from_shape_m"] > settings.OFF_ROUTE_M).all()


def test_valid_readings(silver_dir):
    readings = gpd.read_parquet(silver_dir / "readings.parquet")

    by_vehicle = readings.groupby("vehicle_id")
    outside = by_vehicle["district_id"].apply(lambda ids: ids.isna().sum())
    assert outside[outside > 0].to_dict() == {"73377": 26}
    assert (
        readings["district_id"]
        .isna()
        .equals(readings["subprefecture_id"].isna())
    )
    in_corridor = by_vehicle["corridor_id"].count()
    assert set(in_corridor.index[in_corridor > 0]) == {"78740"}
    # The route without a split point stays, with no distance and no trip.
    excluded = readings["route_id"] == "6820-21"
    assert excluded.sum() == 18
    assert readings["trip_id"].isna().equals(excluded)
    assert readings["distance_along_m"].isna().equals(excluded)
    geographic = readings.geometry.to_crs(4326)
    assert geographic.x.to_numpy() == pytest.approx(readings["lon"], abs=1e-6)
    assert geographic.y.to_numpy() == pytest.approx(readings["lat"], abs=1e-6)


def test_trips_and_jumps_agree_with_the_readings(silver_dir):
    readings = pd.read_parquet(silver_dir / "readings.parquet")
    trips = pd.read_parquet(silver_dir / "trips.parquet")
    jumps = pd.read_parquet(silver_dir / "jumps.parquet")
    refused = pd.read_parquet(silver_dir / "quarantine.parquet")

    assert trips["trip_id"].is_unique
    counted = readings.groupby("trip_id").size()
    expected = trips.set_index("trip_id")["reading_count"]
    assert counted.to_dict() == expected.to_dict()
    of_trip = readings.dropna(subset="trip_id").groupby("trip_id")
    assert (of_trip["captured_at"].diff().dropna() > pd.Timedelta(0)).all()
    behind = of_trip["distance_along_m"].cummax() - readings["distance_along_m"]
    assert behind.max() <= settings.TRIP_MAX_BACKWARD_M
    undone = jumps.loc[jumps["action"] == "quarantine", "after_reading_id"]
    in_quarantine = refused["reason"] == "impossible_jump"
    assert set(undone) == set(refused.loc[in_quarantine, "reading_id"])


def test_outputs_are_sorted(silver_dir):
    for name in ("readings.parquet", "quarantine.parquet"):
        table = pd.read_parquet(silver_dir / name)
        keys = ["vehicle_id", "captured_at", "reading_id"]
        assert table[keys].equals(
            table[keys].sort_values(keys, ignore_index=True)
        )


def test_only_the_routes_in_use_go_on(silver_dir):
    reference = pd.read_parquet(REFERENCE / "route_directions.parquet")
    route_directions = pd.read_parquet(silver_dir / "route_directions.parquet")
    stops = pd.read_parquet(silver_dir / "stops.parquet")
    split_points = pd.read_parquet(silver_dir / "split_points.parquet")

    metro = {r for r in reference["route_id"] if r.startswith("METRÔ")}
    assert metro
    routes = set(reference["route_id"]) - metro
    assert set(split_points["route_id"]) == {"1022-10", "6041-21", "6820-21"}
    # 8010-10 has predictions and no readings.
    assert "8010-10" in routes
    assert set(route_directions["route_id"]) == routes - {"6820-21"}
    assert set(stops["route_id"]) == routes - {"6820-21"}


def test_predictions_match_the_stops_written(silver_dir):
    predictions = pd.read_parquet(silver_dir / "predictions.parquet")
    stops = pd.read_parquet(silver_dir / "stops.parquet")

    assert list(predictions["stop_match"]) == ["matched"] * 5
    keys = ["route_id", "direction_id", "stop_id"]
    assert len(predictions.merge(stops[keys].drop_duplicates())) == 5


def test_report_of_the_real_readings(silver_dir):
    report = json.loads((silver_dir / "quality_report.json").read_text())

    assert report["collection_run_id"] == RUN_ID
    assert report["gtfs_date"] == "2026-12-18"
    assert report["passed"] is True
    assert report["readings"] == {
        "total": 598,
        "valid": 515,
        "quarantined": 83,
        "outside_city": 26,
        "in_corridor": 107,
        "without_trip": 18,
    }
    assert report["quarantine"]["route_not_in_gtfs"]["count"] == 70
    assert report["split"]["excluded"]["too_few_readings"] == {
        "routes": 1,
        "readings": 18,
    }
    assert report["predictions"]["total"] == 5


def test_running_again_gives_the_same_bytes(
    mini_export, silver_dir, tmp_path, lenient
):
    first = build.build(mini_export, REFERENCE, tmp_path)
    before = _contents(first.directory)
    second = build.build(mini_export, REFERENCE, tmp_path)

    assert _contents(second.directory) == before == _contents(silver_dir)
    assert [path.name for path in tmp_path.iterdir()] == [RUN_ID]


@pytest.mark.parametrize("parts", [1, 3, 40])
def test_the_number_of_parts_changes_nothing(
    mini_export, silver_dir, tmp_path, lenient, parts
):
    result = build.build(mini_export, REFERENCE, tmp_path, parts=parts)
    assert _contents(result.directory) == _contents(silver_dir)


def test_rows_are_written_in_groups(
    mini_export, silver_dir, tmp_path, lenient, monkeypatch
):
    # Groups and batches end in the middle of the readings of a vehicle.
    monkeypatch.setattr(build, "_ROW_GROUP_ROWS", 100)
    result = build.build(mini_export, REFERENCE, tmp_path)

    path = result.directory / "readings.parquet"
    assert pq.ParquetFile(path).num_row_groups == 6
    pd.testing.assert_frame_equal(
        pd.read_parquet(path), pd.read_parquet(silver_dir / "readings.parquet")
    )


@pytest.mark.parametrize(("name", "kind"), GEOMETRY_TYPES.items())
def test_geopandas_and_duckdb_read_the_geometries(con, silver_dir, name, kind):
    path = silver_dir / name
    frame = gpd.read_parquet(path)
    geometry = frame.geometry.dropna()

    assert frame.crs.to_epsg() == 31983
    assert set(geometry.geom_type) == {kind}
    column = json.loads(pq.read_schema(path).metadata[b"geo"])["columns"]
    assert column["geometry"]["encoding"] == "WKB"
    assert column["geometry"]["geometry_types"] == [kind]
    rows, types, crs, measure = con.execute(
        """
        SELECT
            count(*),
            list(DISTINCT ST_GeometryType(geometry)::VARCHAR)
                FILTER (WHERE geometry IS NOT NULL),
            list(DISTINCT ST_CRS(geometry)) FILTER (WHERE geometry IS NOT NULL),
            sum(ST_XMin(geometry) + ST_YMax(geometry))
        FROM read_parquet(?)
        """,
        [str(path)],
    ).fetchone()
    assert rows == len(frame) > 0
    assert types == [kind.upper()]
    assert crs == ["EPSG:31983"]
    bounds = geometry.bounds
    assert measure == pytest.approx((bounds["minx"] + bounds["maxy"]).sum())


def test_empty_tables_keep_columns_and_geometry(con, tmp_path, lenient):
    """One vehicle of a route with two directions: no quarantine, no split."""

    def only_ordinary(document):
        return document["_id"].startswith("68595@") and document["route"] == (
            "5701-10"
        )

    export_dir = _edit_export(tmp_path, readings=only_ordinary)
    result = build.build(export_dir, REFERENCE, tmp_path / "out")

    empty = set()
    for name in TABLES:
        path = result.directory / name
        table = pq.read_table(path)
        (rows,) = con.execute(
            "SELECT count(*) FROM read_parquet(?)", [str(path)]
        ).fetchone()
        assert rows == table.num_rows
        if name in GEOMETRY_TYPES:
            frame = gpd.read_parquet(path)
            assert len(frame) == rows
            assert frame.crs.to_epsg() == 31983
        if rows == 0:
            empty.add(name)
            assert table.schema.names
    assert "split_points.parquet" in empty


def test_a_reading_gets_the_first_reason_that_applies(tmp_path, lenient):
    """Moves two readings to Santos, 50 km away, one out of the GTFS."""
    wanted = {"61369": None, "36348": None}

    def move(document):
        vehicle = document["vehicle_id"]
        if vehicle in wanted and wanted[vehicle] is None:
            wanted[vehicle] = document["_id"]
            document["location"]["coordinates"] = [
                {"$numberDouble": "-46.33"},
                {"$numberDouble": "-23.96"},
            ]
        return True

    export_dir = _edit_export(tmp_path, readings=move)
    result = build.build(export_dir, REFERENCE, tmp_path / "out")

    refused = pd.read_parquet(result.directory / "quarantine.parquet")
    refused = refused.set_index("reading_id")
    assert refused.loc[wanted["61369"], "reason"] == "route_not_in_gtfs"
    far = refused.loc[wanted["36348"]]
    assert far["reason"] == "outside_city"
    assert far["distance_outside_city_m"] > settings.OUTSIDE_CITY_M
    assert pd.isna(far["distance_from_shape_m"])
    assert result.report["quarantine"]["outside_city"]["count"] == 1


def _flip_36348(document: dict[str, Any]) -> bool:
    """The API reports the other direction for the vehicle ``36348``."""
    if document["vehicle_id"] == "36348":
        sl = int(document["direction"]["$numberInt"])
        document["direction"]["$numberInt"] = str(3 - sl)
    return True


def test_a_direction_reported_wrong_is_corrected(tmp_path, lenient):
    # 36348 drives direction 1 to the terminal, waits and starts direction 0
    # at 13:35. Reported the other way round, the first part advances 700 m
    # and stays wrong; the second advances 1.7 km and is corrected.
    export_dir = _edit_export(tmp_path, readings=_flip_36348)
    result = build.build(export_dir, REFERENCE, tmp_path / "out")

    readings = pd.read_parquet(result.directory / "readings.parquet")
    vehicle = readings[readings["vehicle_id"] == "36348"]
    second = vehicle["captured_at"] >= pd.Timestamp("2026-12-18T16:35:00Z")
    assert second.sum() == 14
    assert vehicle.loc[second, "direction_id"].eq(0).all()
    assert vehicle.loc[second, "reported_direction_id"].eq(1).all()
    assert vehicle.loc[~second, "direction_id"].eq(0).all()
    assert vehicle.loc[~second, "reported_direction_id"].eq(0).all()
    others = readings[readings["vehicle_id"] != "36348"]
    assert others["direction_id"].equals(others["reported_direction_id"])
    trips = pd.read_parquet(result.directory / "trips.parquet")
    corrected = trips.loc[trips["is_direction_corrected"], "trip_id"]
    assert set(corrected) == set(vehicle.loc[second, "trip_id"])
    assert result.report["direction_corrections"] == {
        "readings": 14,
        "valid": 14,
        "quarantined": 0,
        "vehicles": 1,
        "stretches": 1,
        "trips": 1,
    }


def test_a_corrected_reading_far_from_the_right_shape_is_off_route(
    tmp_path, lenient, monkeypatch
):
    # The API snapped it to a street of the reported direction only. The
    # shapes of 2202-10 run together there, so it is moved away here.
    correct = direction.correct_directions

    def moved_away(readings, route_directions):
        result = correct(readings, route_directions)
        corrected = (
            result.readings["direction_id"]
            != (result.readings["reported_direction_id"])
        )
        if corrected.any():
            result.readings.loc[corrected.idxmax(), "distance_from_shape_m"] = (
                80
            )
        return result

    monkeypatch.setattr(direction, "correct_directions", moved_away)
    export_dir = _edit_export(tmp_path, readings=_flip_36348)
    result = build.build(export_dir, REFERENCE, tmp_path / "out")

    refused = pd.read_parquet(result.directory / "quarantine.parquet")
    far = refused[refused["direction_id"] != refused["reported_direction_id"]]
    assert far["reason"].tolist() == ["off_route"]
    assert far["captured_at"].tolist() == [pd.Timestamp("2026-12-18T16:35:24Z")]
    readings = pd.read_parquet(result.directory / "readings.parquet")
    assert not readings["reading_id"].isin(far["reading_id"]).any()
    # 78740, and 2 readings of 36348 off the shape it reports, as before.
    assert result.report["quarantine"]["off_route"]["count"] == 6 + 2 + 1
    assert result.report["direction_corrections"]["readings"] == 14
    assert result.report["direction_corrections"]["quarantined"] == 1


def test_no_reading_in_the_gtfs(tmp_path):
    export_dir = _edit_export(
        tmp_path, readings=lambda document: document["route"] == "PAE2-10"
    )
    result = build.build(export_dir, REFERENCE, tmp_path / "out")

    assert result.report["passed"] is False
    assert result.report["quarantine"]["route_not_in_gtfs"]["rate"] == 1
    assert pq.read_metadata(result.directory / "trips.parquet").num_rows == 0


def test_rates_above_the_limit_exit_with_an_error(mini_export, tmp_path):
    result = _run(
        mini_export, "--reference-dir", REFERENCE, "--out-dir", tmp_path
    )

    assert result.exit_code == 1
    assert "route_not_in_gtfs" in result.output
    # Nothing that looks approved: only the folder with another name.
    rejected = tmp_path / f"{RUN_ID}.rejected"
    assert [path.name for path in tmp_path.iterdir()] == [rejected.name]
    assert str(rejected) in result.output
    assert {path.name for path in rejected.iterdir()} == OUTPUTS
    report = json.loads((rejected / "quality_report.json").read_text())
    assert report["passed"] is False
    assert report["quarantine"]["route_not_in_gtfs"]["passed"] is False


def test_a_rejected_run_keeps_the_previous_result(mini_export, tmp_path):
    with pytest.MonkeyPatch.context() as patch:
        _accept_any_rate(patch)
        approved = build.build(mini_export, REFERENCE, tmp_path)
    before = _contents(approved.directory)

    for _ in range(2):
        rejected = build.build(mini_export, REFERENCE, tmp_path)
        assert rejected.directory != approved.directory
        assert _contents(approved.directory) == before


def test_a_failure_keeps_the_previous_result(
    mini_export, tmp_path, lenient, monkeypatch
):
    approved = build.build(mini_export, REFERENCE, tmp_path)
    before = _contents(approved.directory)

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(build.quality, "build_report", fail)
    result = _run(
        mini_export, "--reference-dir", REFERENCE, "--out-dir", tmp_path
    )

    assert result.exit_code == 1
    assert "peabiru silver: disk full" in result.output
    assert not isinstance(result.exception, OSError)
    assert [path.name for path in tmp_path.iterdir()] == [RUN_ID]
    assert _contents(approved.directory) == before


def test_a_failed_swap_puts_the_previous_result_back(
    mini_export, tmp_path, lenient, monkeypatch
):
    approved = build.build(mini_export, REFERENCE, tmp_path)
    before = _contents(approved.directory)
    rename = pathlib.Path.rename

    def fail_on_partial(self, target):
        if self.name == f"{RUN_ID}.partial":
            raise OSError("no")
        return rename(self, target)

    monkeypatch.setattr(pathlib.Path, "rename", fail_on_partial)
    with pytest.raises(OSError, match="no"):
        build.build(mini_export, REFERENCE, tmp_path)

    assert _contents(approved.directory) == before
    assert [path.name for path in tmp_path.iterdir()] == [RUN_ID]


def test_recovers_from_a_run_killed_in_the_swap(mini_export, tmp_path, lenient):
    """The previous result is under another name, and the new one is lost."""
    (tmp_path / f"{RUN_ID}.old").mkdir()
    (tmp_path / f"{RUN_ID}.old" / "kept").touch()
    (tmp_path / f"{RUN_ID}.partial").mkdir()
    (tmp_path / "other-run").mkdir()
    empty = _edit_export(tmp_path / "edited", readings=lambda document: False)

    with pytest.raises(build.BuildError, match="no readings"):
        build.build(empty, REFERENCE, tmp_path)
    assert (tmp_path / RUN_ID / "kept").exists()

    build.build(mini_export, REFERENCE, tmp_path)
    assert {path.name for path in tmp_path.iterdir()} == {
        RUN_ID,
        "other-run",
        "edited",
    }


def _without_layer(root):
    reference = root / "reference"
    shutil.copytree(REFERENCE, reference)
    (reference / "districts.parquet").unlink()
    return _edit_export(root), reference


def _corrupted(root):
    export_dir = _edit_export(root)
    (export_dir / "readings.jsonl.gz").write_bytes(b"")
    return export_dir, REFERENCE


def _another_day(root):
    reference = root / "reference"
    shutil.copytree(REFERENCE, reference)
    path = reference / "manifest.json"
    path.write_text(
        path.read_text(encoding="utf-8").replace("2026-12-18", "2026-12-17"),
        encoding="utf-8",
    )
    return _edit_export(root), reference


def _no_manifest(root):
    return root, REFERENCE


def _broken_manifest(root):
    (root / "manifest.json").write_text("{", encoding="utf-8")
    return root, REFERENCE


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (_without_layer, "peabiru reference geosampa"),
        (_corrupted, "does not match the sha256"),
        (_another_day, "peabiru reference gtfs"),
        (_no_manifest, "is not an export"),
        (_broken_manifest, "manifest.json"),
    ],
)
def test_bad_inputs_stop_before_writing(tmp_path, make, message):
    export_dir, reference = make(tmp_path)
    out_dir = tmp_path / "out"

    result = _run(
        export_dir, "--reference-dir", reference, "--out-dir", out_dir
    )

    assert result.exit_code == 1
    assert result.output.startswith("peabiru silver: ")
    assert message in result.output
    assert not out_dir.exists()


@pytest.mark.parametrize(
    "run_id",
    ["", ".", "..", "../x", "a/b", "/tmp/x", "a.partial", "a.rejected", 3],
)
def test_run_id_must_be_a_folder_name(tmp_path, run_id):
    export_dir = _edit_export(tmp_path, run_id=run_id)
    with pytest.raises(build.BuildError, match="collection run id"):
        build.build(export_dir, REFERENCE, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_the_split_uses_the_routes_of_every_part(silver_dir):
    """The fits are the ones of the split on the whole export."""
    split_points = pd.read_parquet(silver_dir / "split_points.parquet")
    by_route = split_points.set_index("route_id")
    assert by_route.loc["1022-10", "readings_0"] == 57
    assert by_route.loc["1022-10", "readings_1"] == 116
    assert by_route.loc["6820-21", "excluded_reason"] == split.TOO_FEW_READINGS
