"""Tests for the load of the silver into BigQuery.

Everything before the upload is checked on a small silver made here, without
network or login. The ones over the 2-hour sample, which is not in git, are
skipped without it. The ones marked ``bigquery`` write a few rows to a dataset
of their own and delete it at the end.
"""

import json
import pathlib
import uuid

import geopandas as gpd
from google.auth import exceptions as auth_exceptions
from google.cloud import bigquery
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pyproj
import pytest
import shapely
import typer.testing

from peabiru import cli
from peabiru import config
from peabiru.gold import load
from peabiru.silver import build
from peabiru.silver import corridors

RUN_ID = "test-run"
GTFS_DATE = "2026-12-18"
START = pd.Timestamp("2026-12-18T16:00:00Z")
END = pd.Timestamp("2026-12-18T16:10:00Z")

# Longitude and latitude of the stops and of the vertices of the shapes.
PRACA = (-46.6333, -23.5505)
LAPA = (-46.7017, -23.5229)
TERMINAL = (-46.787131, -23.431924)

DATA = pathlib.Path(__file__).parents[2] / "data"
SAMPLE = DATA / "silver" / "amostra-2026-12-18"
# The GTFS of the sample. data/reference has the one of the latest collection.
REFERENCE = DATA / "reference-2026-12-18"
needs_sample = pytest.mark.skipif(
    not (SAMPLE.is_dir() and REFERENCE.is_dir()),
    reason=f"needs the local sample, out of git: {SAMPLE} and {REFERENCE}",
)
PREDICTION_ROUTES = [
    "6450-10",
    "172R-10",
    "5105-10",
    "2730-10",
    "6200-10",
    "5300-10",
    "3459-10",
    "4313-10",
    "6000-10",
    "576C-10",
]

_TO_UTM = pyproj.Transformer.from_crs(
    "EPSG:4326", "EPSG:31983", always_xy=True
).transform


def _point(lon: float, lat: float) -> bytes:
    return shapely.to_wkb(shapely.Point(_TO_UTM(lon, lat)))


def _line(*points: tuple[float, float]) -> bytes:
    return shapely.to_wkb(shapely.LineString([_TO_UTM(*p) for p in points]))


def _write(path: pathlib.Path, rows: list[dict], schema: pa.Schema) -> None:
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), path)


def _reading(trip_id: str | None, route_id: str, distance: float | None):
    return {
        "reading_id": uuid.uuid4().hex,
        "vehicle_id": "v1",
        "route_id": route_id,
        "direction_id": 0,
        "captured_at": START,
        "lon": PRACA[0],
        "lat": PRACA[1],
        "trip_id": trip_id,
        "distance_along_m": distance,
        "corridor_id": 3 if route_id == "B" else None,
        "geometry": _point(*PRACA),
    }


def _trip(trip_id: str, route_id: str):
    return {
        "trip_id": trip_id,
        "vehicle_id": "v1",
        "route_id": route_id,
        "direction_id": 0,
        "started_at": START,
        "ended_at": END,
        "is_complete": True,
        "start_reason": "gap",
    }


def _edit_report(silver_dir: pathlib.Path, **changes) -> None:
    path = silver_dir / "quality_report.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), **changes}))


def make_silver(root: pathlib.Path, run_id: str = RUN_ID) -> pathlib.Path:
    """Writes a silver with an ordinary route, a split and an excluded one."""
    out = root / run_id
    out.mkdir(parents=True)
    # The trips of "B" come first in the file, but not in the order of the ids.
    trips = [_trip("t3", "B"), _trip("t1", "A"), _trip("t2", "split")]
    _write(out / "trips.parquet", trips, build.TRIPS_SCHEMA)
    readings = [
        _reading("t1", "A", 10.0),
        _reading("t1", "A", 20.0),
        _reading("t2", "split", 5.0),
        _reading("t3", "B", 7.5),
        _reading(None, "excluded", None),
    ]
    _write(out / "readings.parquet", readings, build.READINGS_SCHEMA)
    directions = [("A", 0), ("A", 1), ("B", 0), ("split", 0), ("split", 1)]
    line = _line(PRACA, LAPA, TERMINAL)
    _write(
        out / "route_directions.parquet",
        [
            {
                "route_id": route_id,
                "direction_id": direction_id,
                "length_m": shapely.from_wkb(line).length,
                "geometry": line,
            }
            for route_id, direction_id in directions
        ],
        build.ROUTE_DIRECTIONS_SCHEMA,
    )
    _write(
        out / "stops.parquet",
        [
            {
                "route_id": route_id,
                "direction_id": 0,
                "stop_sequence": 1,
                "stop_id": "301790",
                "stop_name": "Praça",
                "distance_along_m": 1.0,
                "geometry": _point(*place),
            }
            for route_id, place in (("A", TERMINAL), ("B", PRACA))
        ],
        build.STOPS_SCHEMA,
    )
    _write(
        out / "split_points.parquet",
        [
            {"route_id": "split", "excluded_reason": None},
            {"route_id": "excluded", "excluded_reason": "poor_fit"},
        ],
        build.SPLIT_POINTS_SCHEMA,
    )
    _write(
        out / "predictions.parquet",
        [
            {
                "vehicle_id": "v1",
                "route_id": "A",
                "direction_id": 0,
                "stop_id": stop_id,
                "queried_at": START,
                "arrival_at": END,
            }
            for stop_id in ("301790", None)
        ],
        build.PREDICTIONS_SCHEMA,
    )
    report = {
        "collection_run_id": run_id,
        "gtfs_date": GTFS_DATE,
        "passed": True,
        "readings": {"valid": len(readings)},
        "trips": {"total": len(trips)},
        "predictions": {"total": 2},
    }
    (out / "quality_report.json").write_text(json.dumps(report))
    return out


def _corridor_vertex(feature_code: int, north_m: float) -> tuple:
    """A vertex of a corridor feature of ``make_reference``, in metres."""
    x, y = _TO_UTM(*PRACA)
    return (x + 1000 * feature_code, y + north_m)


def make_reference(root: pathlib.Path) -> pathlib.Path:
    """Writes the three layers that the load reads."""
    root.mkdir(parents=True)
    # The GTFS has only one direction of "split", and it can be any of them.
    bands = [("A", 0), ("A", 1), ("B", 0), ("split", 1), ("metro", 0)]
    pd.DataFrame(
        [
            (route_id, direction_id, h * 3600, h * 3600 + 3540, 600 + h)
            for route_id, direction_id in bands
            for h in (0, 13, 23)
        ],
        columns=[
            "route_id",
            "direction_id",
            "start_secs",
            "end_secs",
            "headway_secs",
        ],
    ).to_parquet(root / "scheduled_headways.parquet")
    corridors = [
        (1, 3, "CORREDOR X - TRECHO Y", "Em Operação", "SPtrans"),
        (2, 3, "CORREDOR X", "Em Operação", "SPtrans"),
        (3, 1, "CORREDOR Z", "Em Operação", "SPtrans"),
        (4, 9, "EMTU", "Em Operação", "EMTU"),
        (5, 8, "FUTURO", "Futuro", "SPtrans"),
    ]
    gpd.GeoDataFrame(
        pd.DataFrame(
            corridors,
            columns=[
                "cd_identificador",
                "cd_identificador_original",
                "nm_corredor",
                "dc_tipo_status_corredor_onibus",
                "nm_origem",
            ],
        ),
        # Each one east of the one before, so that they can be told apart.
        geometry=[
            shapely.LineString(
                [_corridor_vertex(code, 0), _corridor_vertex(code, 100)]
            )
            for code, *_ in corridors
        ],
        crs="EPSG:31983",
    ).to_parquet(root / "corridors.parquet")
    # The return half of "split" has no headsign of its own.
    headsigns = [
        ("A", 0, "Terminal", "Terminal - Praça"),
        ("A", 1, "Praça", "Terminal - Praça"),
        ("B", 0, "Lapa", "Lapa - Luz"),
        ("split", 0, "Centro", "Vila Nova  - Centro "),
        ("metro", 0, "Luz", "Luz - Lapa"),
    ]
    pd.DataFrame(
        headsigns,
        columns=["route_id", "direction_id", "headsign", "route_long_name"],
    ).to_parquet(root / "route_directions.parquet")
    names = (
        "scheduled_headways.parquet",
        "corridors.parquet",
        "route_directions.parquet",
    )
    files = {name: {"file": name, "date": GTFS_DATE} for name in names}
    (root / "manifest.json").write_text(json.dumps({"files": files}))
    return root


@pytest.fixture
def silver_dir(tmp_path) -> pathlib.Path:
    return make_silver(tmp_path / "silver")


@pytest.fixture
def reference_dir(tmp_path) -> pathlib.Path:
    return make_reference(tmp_path / "reference")


@pytest.fixture
def prepare(silver_dir, reference_dir, tmp_path):
    """Prepares the small silver; gives the result and the tables."""

    def run(routes=None):
        work_dir = tmp_path / uuid.uuid4().hex
        work_dir.mkdir()
        prepared = load.prepare(
            silver_dir, reference_dir, work_dir, routes=routes
        )
        return prepared, {
            table.name: pq.read_table(table.path) for table in prepared.tables
        }

    return run


def _keys(table: pa.Table, *columns: str) -> list[tuple]:
    return sorted(zip(*(table[c].to_pylist() for c in columns), strict=True))


def test_tables_have_the_columns_of_the_contract(prepare):
    prepared, tables = prepare()

    assert prepared.dataset == "peabiru_test_run"
    assert {name: table.column_names for name, table in tables.items()} == {
        "src_readings": [
            "trip_key",
            "captured_at",
            "distance_along_m",
            "corridor_id",
            "lon",
            "lat",
        ],
        "src_trips": [
            "trip_key",
            "vehicle_id",
            "route_id",
            "direction_id",
            "started_at",
            "ended_at",
            "is_complete",
            "start_reason",
        ],
        "src_stops": [
            "route_id",
            "direction_id",
            "stop_sequence",
            "stop_id",
            "stop_name",
            "distance_along_m",
            "geography",
        ],
        "src_route_directions": [
            "route_id",
            "direction_id",
            "length_m",
            "is_split",
            "headsign",
            "shape_lons",
            "shape_lats",
            "shape_distances_m",
            "geography",
        ],
        "src_scheduled_headways": [
            "route_id",
            "direction_id",
            "hour",
            "headway_secs",
        ],
        "src_corridors": ["corridor_id", "name", "geography"],
        "src_predictions": [
            "vehicle_id",
            "route_id",
            "direction_id",
            "stop_id",
            "queried_at",
            "arrival_at",
        ],
    }
    assert [t.rows for t in prepared.tables] == [
        tables[t.name].num_rows for t in prepared.tables
    ]


def test_only_readings_with_a_trip_go(prepare):
    _, tables = prepare()

    readings = tables["src_readings"]
    assert _keys(readings, "trip_key", "distance_along_m") == [
        (1, 10.0),
        (1, 20.0),
        (2, 5.0),
        (3, 7.5),
    ]
    assert readings["captured_at"].to_pylist() == [START] * 4
    assert set(readings["lon"].to_pylist()) == {PRACA[0]}
    assert set(readings["lat"].to_pylist()) == {PRACA[1]}


def test_routes_keep_only_their_rows_and_the_same_trip_key(prepare):
    _, everything = prepare()
    _, some = prepare(["B"])

    assert _keys(everything["src_trips"], "trip_key", "route_id") == [
        (1, "A"),
        (2, "split"),
        (3, "B"),
    ]
    assert _keys(some["src_trips"], "trip_key", "route_id") == [(3, "B")]
    assert some["src_readings"]["trip_key"].to_pylist() == [3]
    for name, table in some.items():
        if "route_id" in table.column_names:
            assert set(table["route_id"].to_pylist()) <= {"B"}, name
    assert some["src_corridors"] == everything["src_corridors"]
    assert some["src_predictions"].num_rows == 0


def test_geographies_are_longitude_and_latitude(prepare):
    _, tables = prepare()

    stop = shapely.from_wkb(tables["src_stops"]["geography"][0].as_py())
    assert (stop.x, stop.y) == pytest.approx(TERMINAL, abs=1e-6)
    line = shapely.from_wkb(
        tables["src_route_directions"]["geography"][0].as_py()
    )
    assert line.coords[0] == pytest.approx(PRACA, abs=1e-6)


def test_shape_arrays_have_the_vertices_of_the_silver_in_order(prepare):
    _, tables = prepare()

    row = tables["src_route_directions"].to_pylist()[0]
    vertices = list(zip(row["shape_lons"], row["shape_lats"], strict=True))
    assert vertices == [
        pytest.approx(place, abs=1e-6) for place in (PRACA, LAPA, TERMINAL)
    ]
    assert vertices == list(shapely.from_wkb(row["geography"]).coords)


def test_shape_distances_are_metres_of_the_silver(prepare):
    _, tables = prepare()

    row = tables["src_route_directions"].to_pylist()[0]
    start, middle, end = row["shape_distances_m"]
    assert start == 0
    # Measured in the metric CRS of the silver, where distance_along_m is too.
    assert middle == pytest.approx(
        shapely.Point(_TO_UTM(*PRACA)).distance(shapely.Point(_TO_UTM(*LAPA)))
    )
    assert end == row["length_m"]


def test_the_return_half_takes_the_other_side_of_the_name(prepare):
    _, tables = prepare()

    directions = tables["src_route_directions"].to_pylist()
    assert {
        (row["route_id"], row["direction_id"]): row["headsign"]
        for row in directions
    } == {
        ("A", 0): "Terminal",
        ("A", 1): "Praça",
        ("B", 0): "Lapa",
        ("split", 0): "Centro",
        ("split", 1): "Vila Nova",
    }


@pytest.mark.parametrize(
    ("name", "outbound", "expected"),
    [
        ("Cptm Perus - Morro Doce", "Morro Doce", "Cptm Perus"),
        ("Morro Doce - Cptm Perus", "Morro Doce", "Cptm Perus"),
        (" Perus  -  Morro Doce ", "Morro Doce  ", "Perus"),
        # A hyphen without spaces belongs to the name of a place.
        ("Grajaú - Embu-guaçu", "Embu-guaçu", "Grajaú"),
        ("Terminais - Terminais", "Terminais", "Terminais"),
        # The outbound headsign may have the separator, and so may the rest.
        ("Vila - Metrô - Masp ", "Metrô - Masp ", "Vila"),
        ("Vila - Metrô - Masp", "Vila - Metrô", "Masp"),
        ("Vila - Metrô - Masp", "Masp", "Vila - Metrô"),
        ("Vila - Metrô - Masp", "Vila", "Metrô - Masp"),
        # In the middle it is no end of the name.
        ("Vila - Metrô - Masp", "Metrô", None),
        # At both ends, and each one leaves another name.
        ("Vila - Metrô - Vila", "Vila", None),
        # An end of the name, but not a whole place.
        ("Vila Nova - Centro", "Vila", None),
        ("Grajaú - Embu-guaçu", "guaçu", None),
        ("Vila - Centro", "Luz", None),
        # Only the spaces at the ends are forgiven.
        ("Vila - Centro", "centro", None),
        ("Vila - Jd.  Sul", "Jd. Sul", None),
        ("Circular", "Circular", None),
        (" - Centro", "Centro", None),
        ("Centro - ", "Centro", None),
        ("Vila - Centro", "", None),
        (None, "Centro", None),
        ("Vila - Centro", None, None),
    ],
)
def test_return_headsign(name, outbound, expected):
    assert load.return_headsign(name, outbound) == expected


def test_a_headsign_of_the_gtfs_is_never_replaced(prepare, reference_dir):
    path = reference_dir / "route_directions.parquet"
    layer = pd.read_parquet(path)
    # "A" has two directions of its own and "B" one, and neither was cut.
    layer.loc[layer["route_id"] == "A", "route_long_name"] = "Terminal - Luz"
    layer.loc[layer["direction_id"] == 1, "headsign"] = None
    extra = pd.DataFrame(
        [("split", 1, "Do GTFS", "Vila Nova - Centro")], columns=layer.columns
    )
    pd.concat([layer, extra]).to_parquet(path)

    _, tables = prepare()

    headsigns = {
        (row["route_id"], row["direction_id"]): row["headsign"]
        for row in tables["src_route_directions"].to_pylist()
    }
    assert headsigns["split", 1] == "Do GTFS"
    assert headsigns["A", 1] is None


def test_both_halves_of_a_split_route_have_the_schedule(prepare):
    _, tables = prepare()

    scheduled = tables["src_scheduled_headways"]
    assert _keys(scheduled, "route_id", "direction_id", "hour") == [
        (route_id, direction_id, hour)
        for route_id, direction_id in (
            ("A", 0),
            ("A", 1),
            ("B", 0),
            ("split", 0),
            ("split", 1),
        )
        for hour in (0, 13, 23)
    ]
    assert set(_keys(scheduled, "hour", "headway_secs")) == {
        (0, 600),
        (13, 613),
        (23, 623),
    }
    assert _keys(
        tables["src_route_directions"], "route_id", "direction_id", "is_split"
    ) == [
        ("A", 0, False),
        ("A", 1, False),
        ("B", 0, False),
        ("split", 0, True),
        ("split", 1, True),
    ]


@pytest.mark.parametrize(
    ("bands", "message"),
    [
        ([(24 * 3600, 24 * 3600 + 3540)], "not inside one hour"),
        ([(4 * 3600, 6 * 3600)], "not inside one hour"),
        ([(3600, 5340), (5400, 7140)], "two bands in the same hour"),
    ],
)
def test_bands_that_are_not_one_per_hour_are_refused(bands, message):
    scheduled = pd.DataFrame(bands, columns=["start_secs", "end_secs"])
    scheduled = scheduled.assign(route_id="A", direction_id=0, headway_secs=60)
    route_directions = pd.DataFrame(
        {"route_id": ["A"], "direction_id": [0], "is_split": [False]}
    )

    with pytest.raises(load.LoadError, match=f"{message}.*: A"):
        load.schedule_by_hour(scheduled, route_directions)


def test_corridors_have_one_name_each(prepare):
    _, tables = prepare()

    names = tables["src_corridors"].select(["corridor_id", "name"])
    assert names.to_pylist() == [
        {"corridor_id": 1, "name": "CORREDOR Z"},
        {"corridor_id": 3, "name": "CORREDOR X"},
    ]


def test_corridors_have_every_feature_in_operation(prepare):
    _, tables = prepare()

    geographies = shapely.from_wkb(
        tables["src_corridors"]["geography"].to_numpy()
    )
    assert [shape.geom_type for shape in geographies] == ["MultiLineString"] * 2
    # The features of each corridor, by their code: 3, then 1 and 2.
    for shape, codes in zip(geographies, ([3], [1, 2]), strict=True):
        assert len(shape.geoms) == len(codes)
        for line, code in zip(shape.geoms, codes, strict=True):
            vertices = [_TO_UTM(*vertex) for vertex in line.coords]
            np.testing.assert_allclose(
                vertices,
                [_corridor_vertex(code, 0), _corridor_vertex(code, 100)],
                atol=1e-3,
            )


def test_predictions_without_a_stop_are_kept(prepare):
    _, tables = prepare()

    stops = tables["src_predictions"]["stop_id"].to_pylist()
    assert stops == ["301790", None]


def test_estimate_follows_the_sizes_of_bigquery(prepare):
    prepared, _ = prepare(["A"])

    sizes = {table.name: table.estimated_bytes for table in prepared.tables}
    # trip_key, captured_at, distance, lon and lat; the corridor is null.
    assert sizes["src_readings"] == 2 * 5 * 8
    # Three integers or floats, "A", "301790", "Praça" and a point.
    assert sizes["src_stops"] == 3 * 8 + 3 + 8 + (2 + 6) + (16 + 24)
    # Two numbers, "A", a boolean, a line of three vertices and three arrays
    # of three numbers, twice. Then "Terminal" and "Praça".
    assert sizes["src_route_directions"] == (
        2 * (2 * 8 + 3 + 1 + (16 + 3 * 24) + 3 * 3 * 8) + (2 + 8) + (2 + 6)
    )
    assert prepared.estimated_bytes == sum(sizes.values())


def _rejected_name(silver_dir: pathlib.Path) -> pathlib.Path:
    return silver_dir.rename(silver_dir.with_name(f"{RUN_ID}.rejected"))


def _rejected_report(silver_dir: pathlib.Path) -> None:
    _edit_report(silver_dir, passed=False)


def _no_stops(silver_dir: pathlib.Path) -> None:
    (silver_dir / "stops.parquet").unlink()


def _no_report(silver_dir: pathlib.Path) -> None:
    (silver_dir / "quality_report.json").unlink()


def _broken_report(silver_dir: pathlib.Path) -> None:
    (silver_dir / "quality_report.json").write_text("{}")


def _fewer_readings(silver_dir: pathlib.Path) -> None:
    path = silver_dir / "readings.parquet"
    pq.write_table(pq.read_table(path).slice(1), path)


def _cut_file(silver_dir: pathlib.Path) -> None:
    path = silver_dir / "trips.parquet"
    path.write_bytes(path.read_bytes()[:-20])


def _old_columns(silver_dir: pathlib.Path) -> None:
    path = silver_dir / "stops.parquet"
    pq.write_table(pq.read_table(path).drop_columns("stop_name"), path)


def _another_gtfs(silver_dir: pathlib.Path) -> None:
    _edit_report(silver_dir, gtfs_date="2026-12-19")


def _bad_run_id(silver_dir: pathlib.Path) -> None:
    _edit_report(silver_dir, collection_run_id="test.run")


@pytest.fixture
def no_cloud(monkeypatch, tmp_path):
    """Sets the variables and fails the test if anything would be sent."""

    def fail(*args, **kwargs):
        raise AssertionError("tried to reach BigQuery")

    monkeypatch.setattr(bigquery, "Client", fail)
    monkeypatch.setenv("GCP_PROJECT", "some-project")
    monkeypatch.delenv("LOAD_MAX_GB", raising=False)
    monkeypatch.chdir(tmp_path)


def _run(*args: str | pathlib.Path) -> typer.testing.Result:
    return typer.testing.CliRunner().invoke(
        cli.app, ["load", *(str(arg) for arg in args)]
    )


@pytest.mark.parametrize(
    ("spoil", "message"),
    [
        (_rejected_name, "not an approved silver"),
        (_rejected_report, "was rejected"),
        (_no_stops, "incomplete: no stops.parquet"),
        (_no_report, "incomplete: no quality_report.json"),
        (_broken_report, "not a quality report"),
        (_fewer_readings, "has 4 rows and the quality report says 5"),
        (_cut_file, "cannot read the inputs"),
        (_old_columns, "has no column stop_name"),
        (_another_gtfs, "used the GTFS of 2026-12-19"),
        (_bad_run_id, "cannot name a dataset"),
    ],
)
def test_a_bad_silver_stops_before_sending(
    no_cloud, silver_dir, reference_dir, spoil, message
):
    directory = spoil(silver_dir) or silver_dir

    result = _run(directory, "--reference-dir", reference_dir)

    assert result.exit_code == 1
    assert message in result.output


@pytest.mark.parametrize(
    ("routes", "message"),
    [
        ("A,nope", "the silver has no route nope"),
        ("excluded", "excluded (left out by the split: poor_fit)"),
    ],
)
def test_a_route_with_nothing_to_load_stops_before_sending(
    no_cloud, silver_dir, reference_dir, routes, message
):
    result = _run(
        silver_dir, "--reference-dir", reference_dir, "--routes", routes
    )

    assert result.exit_code == 1
    assert message in result.output


@pytest.mark.parametrize("routes", ["", " , "])
def test_an_empty_list_of_routes_does_not_mean_all(
    no_cloud, silver_dir, reference_dir, routes
):
    result = _run(
        silver_dir, "--reference-dir", reference_dir, "--routes", routes
    )

    assert result.exit_code == 2


def test_above_the_limit_shows_the_estimate_and_stops(
    no_cloud, monkeypatch, silver_dir, reference_dir
):
    monkeypatch.setenv("LOAD_MAX_GB", "0.000001")

    result = _run(silver_dir, "--reference-dir", reference_dir)

    assert result.exit_code == 1
    assert "src_readings" in result.output
    assert "above LOAD_MAX_GB (1e-06); nothing was sent" in result.output


@pytest.mark.parametrize(
    ("layer", "command"),
    [
        ("corridors.parquet", "geosampa"),
        ("scheduled_headways.parquet", "gtfs"),
        ("route_directions.parquet", "gtfs"),
    ],
)
def test_a_missing_layer_stops_before_sending(
    no_cloud, silver_dir, reference_dir, layer, command
):
    (reference_dir / layer).unlink()

    result = _run(silver_dir, "--reference-dir", reference_dir)

    assert result.exit_code == 1
    assert f"no {layer}; run `peabiru reference {command}`" in result.output


def test_headsigns_of_another_gtfs_stop_before_sending(
    no_cloud, silver_dir, reference_dir
):
    path = reference_dir / "manifest.json"
    known = json.loads(path.read_text())
    known["files"]["route_directions.parquet"]["date"] = "2026-12-19"
    path.write_text(json.dumps(known))

    result = _run(silver_dir, "--reference-dir", reference_dir)

    assert result.exit_code == 1
    assert "route_directions.parquet" in result.output
    assert "of 2026-12-19" in result.output


def test_a_reference_without_route_names_stops_before_sending(
    no_cloud, silver_dir, reference_dir
):
    path = reference_dir / "route_directions.parquet"
    layer = pd.read_parquet(path)
    layer.drop(columns="route_long_name").to_parquet(path)

    result = _run(silver_dir, "--reference-dir", reference_dir)

    assert result.exit_code == 1
    assert "has no column route_long_name" in result.output
    assert (
        f"run `peabiru reference gtfs data/raw/gtfs/{GTFS_DATE}.zip`"
        in result.output
    )


def test_settings_errors_do_not_show_the_env_file(
    no_cloud, monkeypatch, tmp_path, silver_dir
):
    monkeypatch.delenv("GCP_PROJECT")
    (tmp_path / ".env").write_text("SPTRANS_TOKEN=fake-token-123\n")

    result = _run(silver_dir)

    assert result.exit_code == 1
    assert "GCP_PROJECT: Field required" in result.output
    assert "fake-token-123" not in result.output
    with pytest.raises(ValueError, match="gcp_project") as raised:
        config.GoldSettings()
    assert "fake-token-123" not in str(raised.value)


def test_gold_settings(monkeypatch):
    monkeypatch.setenv("GCP_PROJECT", "some-project")
    monkeypatch.delenv("LOAD_MAX_GB", raising=False)
    assert config.GoldSettings(_env_file=None).load_max_gb == 3

    monkeypatch.setenv("LOAD_MAX_GB", "0")
    with pytest.raises(ValueError, match="load_max_gb"):
        config.GoldSettings(_env_file=None)


def test_no_login_is_a_clear_error(
    no_cloud, monkeypatch, silver_dir, reference_dir
):
    def no_login(*args, **kwargs):
        raise auth_exceptions.DefaultCredentialsError("no credentials")

    monkeypatch.setattr(bigquery, "Client", no_login)

    result = _run(silver_dir, "--reference-dir", reference_dir)

    assert result.exit_code == 1
    assert "no credentials (tables replaced before that: none)" in result.output


@needs_sample
def test_sample_keys_and_schedule(tmp_path):
    tables = {}
    for name, routes in (("all", None), ("some", PREDICTION_ROUTES)):
        (tmp_path / name).mkdir()
        prepared = load.prepare(
            SAMPLE, REFERENCE, tmp_path / name, routes=routes
        )
        tables[name] = {t.name: pq.read_table(t.path) for t in prepared.tables}

    silver = pq.read_table(SAMPLE / "readings.parquet", columns=["trip_id"])
    assert (
        tables["all"]["src_readings"].num_rows
        == silver.num_rows - silver["trip_id"].null_count
    )
    trips = tables["all"]["src_trips"].to_pandas()
    expected = trips[trips["route_id"].isin(PREDICTION_ROUTES)]
    pd.testing.assert_frame_equal(
        tables["some"]["src_trips"].to_pandas(),
        expected.reset_index(drop=True),
    )

    scheduled = tables["all"]["src_scheduled_headways"].to_pandas()
    assert scheduled["hour"].between(0, 23).all()
    directions = tables["all"]["src_route_directions"].to_pandas()
    halves = directions[directions["is_split"]]
    assert len(halves) == 2 * 204
    with_schedule = set(
        zip(scheduled["route_id"], scheduled["direction_id"], strict=True)
    )
    assert with_schedule >= set(
        zip(halves["route_id"], halves["direction_id"], strict=True)
    )

    # The arrays of every shape, the ones BigQuery changes included, against
    # the silver, vertex by vertex.
    shapes = gpd.read_parquet(SAMPLE / "route_directions.parquet")
    assert list(directions["route_id"]) == list(shapes["route_id"])
    in_degrees = shapes.geometry.to_crs("EPSG:4326")
    for row, line, line_m in zip(
        directions.itertuples(), in_degrees, shapes.geometry, strict=True
    ):
        vertices = np.column_stack([row.shape_lons, row.shape_lats])
        np.testing.assert_array_equal(vertices, shapely.get_coordinates(line))
        distances = row.shape_distances_m
        assert len(distances) == len(vertices)
        assert distances[0] == 0
        assert distances[-1] == row.length_m
        assert (np.diff(distances) > 0).all()
        # Where the silver puts each vertex along the shape. A shape that goes
        # over the same place twice has two answers, so compare the places.
        on_line = shapely.line_interpolate_point(line_m, distances)
        away = shapely.distance(
            on_line, shapely.points(shapely.get_coordinates(line_m))
        )
        assert away.max() < 1e-6

    # The return halves too, which the GTFS leaves without one.
    assert directions["headsign"].notna().all()
    by_key = directions.set_index(["route_id", "direction_id"])["headsign"]
    # "Cptm Perus - Morro Doce" in routes.txt.
    assert by_key["1014-10", 0] == "Morro Doce"
    assert by_key["1014-10", 1] == "Cptm Perus"
    # "Pq. Vl. Maria - Term. Princ. Isabel - Circular" and
    # "Pq. Continental - Metrô - Trianon - Masp ".
    assert by_key["271C-10", 1] == "Pq. Vl. Maria"
    assert by_key["874C-10", 1] == "Pq. Continental"

    # Every feature of the corridors, vertex by vertex.
    layer = corridors.usable_corridors(
        gpd.read_parquet(REFERENCE / "corridors.parquet")
    )
    loaded = tables["all"]["src_corridors"].to_pandas()
    assert len(loaded) == 13
    shapes = shapely.from_wkb(loaded["geography"].to_numpy())
    assert shapely.get_num_geometries(shapes).sum() == len(layer) == 33
    layer = layer.sort_values(["cd_identificador_original", "cd_identificador"])
    np.testing.assert_array_equal(
        shapely.get_coordinates(shapes),
        shapely.get_coordinates(layer.geometry.to_crs("EPSG:4326")),
    )

    # Terminal Jardim Britânia, as in stops.txt of the GTFS.
    stops = tables["all"]["src_stops"].to_pandas()
    wkb = stops.loc[stops["stop_id"] == "301790", "geography"].iloc[0]
    stop = shapely.from_wkb(wkb)
    assert (stop.x, stop.y) == pytest.approx(TERMINAL, abs=1e-6)


@pytest.mark.bigquery
def test_loading_again_replaces_the_tables(tmp_path, reference_dir):
    settings = config.GoldSettings()
    run_id = f"test-{uuid.uuid4().hex[:12]}"
    silver_dir = make_silver(tmp_path / "silver", run_id)
    dataset = load.dataset_name(run_id)

    def run(name: str, routes=None):
        (tmp_path / name).mkdir()
        prepared = load.prepare(
            silver_dir, reference_dir, tmp_path / name, routes=routes
        )
        return prepared, load.send(prepared, settings.gcp_project)

    with bigquery.Client(
        project=settings.gcp_project, location=load.LOCATION
    ) as client:
        try:
            prepared, first = run("first")
            _, again = run("again")
            assert again == first
            assert [(t.name, t.rows, t.size_bytes) for t in first] == [
                (t.name, t.rows, t.estimated_bytes) for t in prepared.tables
            ]
            for name, types in load.SCHEMAS.items():
                stored = client.get_table(f"{dataset}.{name}").schema
                assert {
                    f.name: f"{f.mode} {f.field_type}".removeprefix("NULLABLE ")
                    for f in stored
                } == types
            query = f"""
                SELECT ST_X(geography) AS lon, ST_Y(geography) AS lat
                FROM {dataset}.src_stops WHERE route_id = 'A'
            """
            (stop,) = client.query_and_wait(query)
            assert (stop.lon, stop.lat) == pytest.approx(TERMINAL, abs=1e-6)

            query = f"""
                SELECT shape_lons, shape_lats, shape_distances_m, length_m
                FROM {dataset}.src_route_directions
                WHERE route_id = 'A' AND direction_id = 0
            """
            (shape,) = client.query_and_wait(query)
            assert (shape.shape_lons[1], shape.shape_lats[1]) == pytest.approx(
                LAPA, abs=1e-6
            )
            assert shape.shape_distances_m[-1] == shape.length_m

            # Fewer rows, and a table left with none.
            rows = {table.name: table.rows for table in run("less", ["B"])[1]}
            assert rows["src_trips"] == 1
            assert rows["src_predictions"] == 0
        finally:
            client.delete_dataset(
                dataset, delete_contents=True, not_found_ok=True
            )
