"""Tests for the export of the gold to Parquet.

The writing is checked against tables made here, without network or login.
The ones marked ``bigquery`` read the datasets of the sample and of the test
of predictions, which ``peabiru load`` and ``dbt build`` must have built. They
only read, with ``list_rows``, and are skipped without a login.
"""

import datetime as dt
import json
import pathlib

import geopandas as gpd
import google.auth
from google.auth import exceptions as auth_exceptions
from google.cloud import bigquery
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely
import typer.testing

from peabiru import cli
from peabiru import config
from peabiru.gold import export
from peabiru.gold import load

RUN_ID = "test-run"
BUILT_AT = "2026-12-20T12:00:00Z"
NOW = dt.datetime(2026, 12, 20, 15, 0, tzinfo=dt.UTC)
LATER = dt.datetime(2026, 12, 21, 9, 30, tzinfo=dt.UTC)
UTC = pa.timestamp("us", tz="UTC")
WINDOW = {
    "start": "2026-12-18T16:14:09.396Z",
    "end": "2026-12-18T18:13:59.643Z",
}

_PASSAGE = pa.schema(
    [
        ("trip_key", pa.int64()),
        ("stop_sequence", pa.int64()),
        ("passed_at", UTC),
        ("is_repeated", pa.bool_()),
    ]
)
_HOURLY = pa.schema(
    [
        ("route_id", pa.string()),
        ("direction_id", pa.int64()),
        ("local_date", pa.date32()),
        ("hour", pa.int64()),
        ("headway_sum_secs", pa.float64()),
    ]
)


def _hourly(rows: list[tuple]) -> pa.Table:
    return pa.Table.from_pylist(
        [dict(zip(_HOURLY.names, row, strict=True)) for row in rows],
        schema=_HOURLY,
    )


def _tables() -> dict[str, pa.Table]:
    """One small table for each name of ``export.KEYS``, out of order."""
    day = dt.date(2026, 12, 18)
    at = dt.datetime(2026, 12, 18, 16, 0, tzinfo=dt.UTC)
    hourly = _hourly(
        [
            ("B", 0, day, 14, 600.1),
            ("A", 1, day, 13, 0.30000000000000004),
            ("A", 1, day, 12, 1e-300),
        ]
    )
    passages = pa.Table.from_pylist(
        [
            {
                "trip_key": 2,
                "stop_sequence": 1,
                "passed_at": at,
                "is_repeated": False,
            },
            {
                "trip_key": 1,
                "stop_sequence": 2,
                "passed_at": at,
                "is_repeated": True,
            },
            {
                "trip_key": 1,
                "stop_sequence": 1,
                "passed_at": at,
                "is_repeated": False,
            },
        ],
        schema=_PASSAGE,
    )
    corridor = pa.table(
        {
            "corridor_id": pa.array([7, None, 3], pa.int64()),
            "local_date": pa.array([day] * 3, pa.date32()),
            "hour": pa.array([13, 13, 13], pa.int64()),
            "speed_kmh": [14.5, 20.0, 9.25],
        }
    )
    replay = pa.table(
        {
            "trip_key": pa.array([2, 1], pa.int64()),
            "instants": pa.array(
                [[at, at + dt.timedelta(seconds=30)], [at]],
                pa.list_(UTC),
            ),
            "lons": pa.array(
                [[-46.6, -46.61], [-46.7]], pa.list_(pa.float64())
            ),
            "lats": pa.array(
                [[-23.5, -23.51], [-23.4]], pa.list_(pa.float64())
            ),
        }
    )
    route_directions = pa.table(
        {
            "route_id": ["B", "A"],
            "direction_id": pa.array([0, 1], pa.int64()),
            "geography": [
                "LINESTRING(-46.6 -23.5, -46.61 -23.51)",
                "MULTILINESTRING((-46.7 -23.4, -46.71 -23.41), "
                "(-46.72 -23.42, -46.73 -23.43))",
            ],
        }
    )
    stops = pa.table(
        {
            "route_id": ["A", "A"],
            "direction_id": pa.array([1, 1], pa.int64()),
            "stop_sequence": pa.array([2, 1], pa.int64()),
            "geography": ["POINT(-46.71 -23.41)", "POINT(-46.7 -23.4)"],
        }
    )
    corridors = pa.table(
        {
            "corridor_id": pa.array([3, 1], pa.int64()),
            "corridor_name": ["X", "Z"],
            "geography": [
                "MULTILINESTRING((-46.7 -23.4, -46.71 -23.41), "
                "(-46.72 -23.42, -46.73 -23.43))",
                "LINESTRING(-46.6 -23.5, -46.61 -23.51)",
            ],
        }
    )
    predictions = pa.table(
        {
            "prediction_key": pa.array([3, 1, 2], pa.int64()),
            "missing_reason": ["no_passage", None, None],
        }
    )
    accuracy = pa.table(
        {
            "route_id": ["A", "A"],
            "lead_from_min": pa.array([5, 0], pa.int64()),
            "median_error_secs": [30.0, -12.5],
        }
    )
    return {
        "stop_passages": passages,
        "headways": passages,
        "route_speed_hourly": hourly,
        "corridor_speed_hourly": corridor,
        "route_wait_hourly": hourly,
        "prediction_errors": predictions,
        "prediction_accuracy": accuracy,
        "replay_trips": replay,
        "route_directions": route_directions,
        "stops": stops,
        "corridors": corridors,
    }


class FakeSource:
    """A dataset in memory, which can lose a table or fail a read."""

    def __init__(
        self,
        tables: dict[str, pa.Table],
        *,
        reported_rows: dict[str, int] | None = None,
        fail_on: str | None = None,
    ) -> None:
        self.tables = tables
        self.reported_rows = reported_rows or {}
        self.fail_on = fail_on
        self.reads: list[str] = []

    def describe(self, names):
        missing = [name for name in names if name not in self.tables]
        if missing:
            raise export.ExportError(
                f"no {', '.join(missing)}; run `dbt build`"
            )
        return {
            name: export.TableInfo(
                rows=self.reported_rows.get(name, self.tables[name].num_rows),
                built_at=BUILT_AT,
                geography=("geography",)
                if "geography" in self.tables[name].column_names
                else (),
            )
            for name in names
        }

    def read(self, name):
        self.reads.append(name)
        if name == self.fail_on:
            raise OSError(f"connection lost reading {name}")
        return self.tables[name]


def _reversed(tables: dict[str, pa.Table]) -> dict[str, pa.Table]:
    return {
        name: table.take(list(range(table.num_rows))[::-1])
        for name, table in tables.items()
    }


def _files(directory: pathlib.Path) -> dict[str, bytes]:
    return {
        path.name: path.read_bytes() for path in sorted(directory.iterdir())
    }


def test_writes_every_table_and_a_manifest(tmp_path):
    result = export.export(
        FakeSource(_tables()), RUN_ID, tmp_path, window=WINDOW, now=NOW
    )

    assert result.directory == tmp_path / RUN_ID
    assert result.dataset == "peabiru_test_run"
    assert [t.name for t in result.tables] == list(export.KEYS)
    assert sorted(p.name for p in result.directory.iterdir()) == sorted(
        [f"{name}.parquet" for name in export.KEYS] + ["manifest.json"]
    )
    manifest = export.read_manifest(result.directory)
    assert manifest["run_id"] == RUN_ID
    assert manifest["dataset"] == "peabiru_test_run"
    assert manifest["exported_at"] == "2026-12-20T15:00:00Z"
    assert manifest["window"] == WINDOW
    for name, table in _tables().items():
        entry = manifest["tables"][name]
        path = result.directory / entry["file"]
        assert (
            entry["rows"] == table.num_rows == pq.read_metadata(path).num_rows
        )
        assert entry["size_bytes"] == path.stat().st_size
        assert len(entry["sha256"]) == 64
        assert entry["sort_key"] == list(export.KEYS[name])
        assert entry["built_at"] == BUILT_AT
    assert [p.name for p in tmp_path.iterdir()] == [RUN_ID]


def test_rows_are_sorted_by_the_key(tmp_path):
    result = export.export(
        FakeSource(_tables()), RUN_ID, tmp_path, window=WINDOW, now=NOW
    )

    def read(name):
        return pq.read_table(result.directory / f"{name}.parquet")

    passages = read("stop_passages")
    assert passages["trip_key"].to_pylist() == [1, 1, 2]
    assert passages["stop_sequence"].to_pylist() == [1, 2, 1]
    assert read("route_wait_hourly")["hour"].to_pylist() == [12, 13, 14]
    # The row outside any corridor comes first.
    assert read("corridor_speed_hourly")["corridor_id"].to_pylist() == [
        None,
        3,
        7,
    ]
    assert read("prediction_errors")["prediction_key"].to_pylist() == [1, 2, 3]


def test_values_and_types_are_kept(tmp_path):
    result = export.export(
        FakeSource(_tables()), RUN_ID, tmp_path, window=WINDOW, now=NOW
    )

    hourly = pq.read_table(result.directory / "route_wait_hourly.parquet")
    assert hourly.schema == _HOURLY
    # Not rounded.
    assert hourly["headway_sum_secs"].to_pylist() == [
        1e-300,
        0.30000000000000004,
        600.1,
    ]
    replay = pq.read_table(result.directory / "replay_trips.parquet")
    assert replay.schema.field("instants").type == pa.list_(UTC)
    assert replay["lons"].to_pylist() == [[-46.7], [-46.6, -46.61]]
    passages = pq.read_table(result.directory / "stop_passages.parquet")
    assert passages.schema == _PASSAGE


def test_geographies_are_geoparquet(tmp_path):
    result = export.export(
        FakeSource(_tables()), RUN_ID, tmp_path, window=WINDOW, now=NOW
    )

    lines = gpd.read_parquet(result.directory / "route_directions.parquet")
    assert lines.geometry.name == "geography"
    assert lines.crs.to_epsg() == 4326 or lines.crs.to_string() == "OGC:CRS84"
    assert list(lines["route_id"]) == ["A", "B"]
    assert lines.geometry.iloc[1].equals(
        shapely.LineString([(-46.6, -23.5), (-46.61, -23.51)])
    )
    geo = json.loads(
        pq.read_schema(result.directory / "route_directions.parquet").metadata[
            b"geo"
        ]
    )
    column = geo["columns"]["geography"]
    assert column["encoding"] == "WKB"
    assert column["geometry_types"] == ["LineString", "MultiLineString"]
    stops = gpd.read_parquet(result.directory / "stops.parquet")
    assert list(stops["stop_sequence"]) == [1, 2]
    assert stops.geometry.iloc[0].equals(shapely.Point(-46.7, -23.4))
    corridors = gpd.read_parquet(result.directory / "corridors.parquet")
    assert list(corridors["corridor_id"]) == [1, 3]
    assert list(corridors.geom_type) == ["LineString", "MultiLineString"]


def test_the_same_tables_in_another_order_give_the_same_files(tmp_path):
    first = export.export(
        FakeSource(_tables()),
        RUN_ID,
        tmp_path / "first",
        window=WINDOW,
        now=NOW,
    )
    second = export.export(
        FakeSource(_reversed(_tables())),
        RUN_ID,
        tmp_path / "second",
        window=WINDOW,
        now=LATER,
    )

    first_files = _files(first.directory)
    second_files = _files(second.directory)
    first_manifest = json.loads(first_files.pop("manifest.json"))
    second_manifest = json.loads(second_files.pop("manifest.json"))
    assert first_files == second_files
    assert first_manifest.pop("exported_at") != second_manifest.pop(
        "exported_at"
    )
    assert first_manifest == second_manifest


def test_exporting_again_replaces_the_folder(tmp_path):
    export.export(
        FakeSource(_tables()), RUN_ID, tmp_path, window=WINDOW, now=NOW
    )
    (tmp_path / RUN_ID / "stray.txt").write_text("old")

    export.export(
        FakeSource(_tables()), RUN_ID, tmp_path, window=WINDOW, now=LATER
    )

    assert not (tmp_path / RUN_ID / "stray.txt").exists()
    manifest = export.read_manifest(tmp_path / RUN_ID)
    assert manifest["exported_at"] == "2026-12-21T09:30:00Z"
    assert [p.name for p in tmp_path.iterdir()] == [RUN_ID]


def test_a_missing_table_writes_nothing(tmp_path):
    tables = _tables()
    del tables["replay_trips"]
    source = FakeSource(tables)

    with pytest.raises(export.ExportError, match="replay_trips"):
        export.export(source, RUN_ID, tmp_path, window=WINDOW, now=NOW)

    assert source.reads == []
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "spoil",
    [
        {"fail_on": "replay_trips"},
        {"reported_rows": {"headways": 4}},
    ],
    ids=["read fails", "rows do not match"],
)
def test_a_failure_keeps_the_previous_export(tmp_path, spoil):
    export.export(
        FakeSource(_tables()), RUN_ID, tmp_path, window=WINDOW, now=NOW
    )
    before = _files(tmp_path / RUN_ID)

    with pytest.raises((OSError, export.ExportError)):
        export.export(
            FakeSource(_tables(), **spoil),
            RUN_ID,
            tmp_path,
            window=WINDOW,
            now=LATER,
        )

    assert [p.name for p in tmp_path.iterdir()] == [RUN_ID]
    assert _files(tmp_path / RUN_ID) == before


def test_a_failure_without_a_previous_export_leaves_no_folder(tmp_path):
    source = FakeSource(_tables(), fail_on="stops")

    with pytest.raises(OSError, match="connection lost"):
        export.export(source, RUN_ID, tmp_path, window=WINDOW, now=NOW)

    assert list(tmp_path.iterdir()) == []


def test_fewer_rows_than_bigquery_says_is_an_error(tmp_path):
    source = FakeSource(_tables(), reported_rows={"headways": 4})

    with pytest.raises(export.ExportError, match="headways has 4 rows"):
        export.export(source, RUN_ID, tmp_path, window=WINDOW, now=NOW)


def test_a_table_without_its_key_is_an_error(tmp_path):
    tables = _tables()
    tables["stops"] = tables["stops"].drop_columns(["stop_sequence"])

    with pytest.raises(export.ExportError, match="stops has no column"):
        export.export(
            FakeSource(tables), RUN_ID, tmp_path, window=WINDOW, now=NOW
        )
    assert list(tmp_path.iterdir()) == []


def test_a_partial_folder_of_a_killed_export_is_removed(tmp_path):
    (tmp_path / f"{RUN_ID}.partial").mkdir()
    (tmp_path / f"{RUN_ID}.partial" / "headways.parquet").write_text("cut")

    export.export(
        FakeSource(_tables()), RUN_ID, tmp_path, window=WINDOW, now=NOW
    )

    assert [p.name for p in tmp_path.iterdir()] == [RUN_ID]


# The window of the collection run.


def _write_source_manifest(
    root: pathlib.Path, run_id: str = RUN_ID, **raw_snapshots
) -> pathlib.Path:
    """Writes the manifest of ``peabiru export``; returns its root."""
    times = {"min": WINDOW["start"], "max": WINDOW["end"], **raw_snapshots}
    readings = {
        "min": "2026-12-18T12:13:45.000Z",
        "max": "2026-12-18T18:13:59.000Z",
    }
    files = {
        "raw_snapshots.jsonl.gz": {"time_field": "received_at", **times},
        "readings.jsonl.gz": {"time_field": "captured_at", **readings},
    }
    directory = root / run_id
    directory.mkdir(parents=True)
    (directory / "manifest.json").write_text(json.dumps({"files": files}))
    return root


def test_the_window_is_when_the_snapshots_arrived(tmp_path):
    # Not when the readings were captured, which starts hours before.
    root = _write_source_manifest(tmp_path / "export")

    assert export.read_window(root, RUN_ID) == WINDOW


@pytest.mark.parametrize(
    "times",
    [
        {"min": None, "max": None},
        {"max": 1797610449396},
        {"min": "yesterday"},
        {"min": "2026-12-18T16:14:09.396"},
        {"min": "2026-12-18T13:14:09.396-03:00"},
        {"min": WINDOW["end"], "max": WINDOW["start"]},
    ],
)
def test_a_window_that_is_not_two_instants_is_an_error(tmp_path, times):
    root = _write_source_manifest(tmp_path / "export", **times)

    with pytest.raises(export.ExportError, match=r"no window.*peabiru export"):
        export.read_window(root, RUN_ID)


@pytest.mark.parametrize("text", ["{", "[]", '{"files": {}}'])
def test_a_manifest_without_the_snapshots_is_an_error(tmp_path, text):
    root = _write_source_manifest(tmp_path / "export")
    (root / RUN_ID / "manifest.json").write_text(text)

    with pytest.raises(export.ExportError, match=r"no window.*peabiru export"):
        export.read_window(root, RUN_ID)


# The command line.


@pytest.fixture
def no_cloud(monkeypatch, tmp_path):
    """Sets the variables and fails the test if anything would be sent."""

    def fail(*args, **kwargs):
        raise AssertionError("tried to reach BigQuery")

    monkeypatch.setattr(bigquery, "Client", fail)
    monkeypatch.setenv("GCP_PROJECT", "some-project")
    monkeypatch.chdir(tmp_path)


def _run(*args: str | pathlib.Path) -> typer.testing.Result:
    return typer.testing.CliRunner().invoke(
        cli.app, ["export-gold", *(str(arg) for arg in args)]
    )


def test_a_bad_run_id_stops_before_reaching_bigquery(no_cloud):
    result = _run("bad/id")

    assert result.exit_code == 1
    assert "cannot name a dataset" in result.output


def test_missing_settings_stop_before_reaching_bigquery(
    no_cloud, monkeypatch, tmp_path
):
    monkeypatch.delenv("GCP_PROJECT")
    (tmp_path / ".env").write_text("SPTRANS_TOKEN=fake-token-123\n")

    result = _run(RUN_ID)

    assert result.exit_code == 1
    assert "GCP_PROJECT: Field required" in result.output
    assert "fake-token-123" not in result.output


def test_no_window_stops_before_reaching_bigquery(no_cloud, tmp_path):
    result = _run(RUN_ID, "--out-dir", tmp_path / "gold")

    assert result.exit_code == 1
    assert "manifest.json" in result.output
    assert "run `peabiru export`" in result.output
    assert not (tmp_path / "gold").exists()


def test_no_login_is_a_clear_error(no_cloud, monkeypatch, tmp_path):
    def no_login(*args, **kwargs):
        raise auth_exceptions.DefaultCredentialsError("no credentials")

    monkeypatch.setattr(bigquery, "Client", no_login)
    export_dir = _write_source_manifest(tmp_path / "export")

    result = _run(
        RUN_ID, "--out-dir", tmp_path / "gold", "--export-dir", export_dir
    )

    assert result.exit_code == 1
    assert "no credentials; nothing was written" in result.output
    assert not (tmp_path / "gold").exists()


def test_the_command_shows_what_it_wrote(no_cloud, monkeypatch, tmp_path):
    monkeypatch.setattr(
        export,
        "export_gold",
        lambda run_id, project, out_dir, export_dir: export.export(
            FakeSource(_tables()), run_id, out_dir, window=WINDOW, now=NOW
        ),
    )

    result = _run(RUN_ID, "--out-dir", tmp_path / "gold")

    assert result.exit_code == 0, result.output
    assert f"Exported peabiru_test_run to {tmp_path / 'gold' / RUN_ID}" in (
        result.output
    )
    assert "replay_trips" in result.output
    assert (tmp_path / "gold" / RUN_ID / "manifest.json").is_file()


# Against BigQuery.

DATA = pathlib.Path(__file__).parents[2] / "data"
DATASETS = ["amostra-2026-12-18", "teste-previsoes-2026-12-18"]


@pytest.fixture(scope="module")
def project() -> str:
    try:
        project = config.GoldSettings().gcp_project
        google.auth.default()
    except (ValueError, auth_exceptions.DefaultCredentialsError) as error:
        pytest.skip(f"needs GCP_PROJECT and a gcloud login: {error}")
    return project


@pytest.mark.bigquery
@pytest.mark.parametrize("run_id", DATASETS)
def test_two_exports_of_bigquery_give_the_same_content(
    project, tmp_path, run_id
):
    if not (DATA / "export" / run_id).is_dir():
        pytest.skip(f"needs the local export of {run_id}, out of git")
    first, second = (
        export.export_gold(run_id, project, tmp_path / name, DATA / "export")
        for name in ("first", "second")
    )

    first_files = _files(first.directory)
    second_files = _files(second.directory)
    first_manifest = json.loads(first_files.pop("manifest.json"))
    second_manifest = json.loads(second_files.pop("manifest.json"))
    assert first_files == second_files
    first_manifest.pop("exported_at")
    second_manifest.pop("exported_at")
    assert first_manifest == second_manifest

    with bigquery.Client(project=project, location=load.LOCATION) as client:
        for name, entry in first_manifest["tables"].items():
            stored = client.get_table(f"{first.dataset}.{name}")
            assert entry["rows"] == stored.num_rows, name
