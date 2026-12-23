"""Tests for ``peabiru export-replay``.

The made-up run and its answers are in ``example.py``. The sample is checked
whole against ``replay_trips``, with the window, the ends and the hours worked
out here in another way.
"""

import bisect
import datetime as dt
import hashlib
import itertools
import json
import math
import pathlib

import duckdb
import numpy as np
import pyarrow.parquet as pq
import pytest
import shapely
import typer.testing

from peabiru import cli
from peabiru.replay import export
from replay import decoder
from replay import example

DATA = pathlib.Path(__file__).parents[2] / "data"
SAMPLE = DATA / "gold" / "amostra-2026-12-18"
SAMPLE_WINDOW = ("2026-12-18T16:14:09.396Z", "2026-12-18T18:13:59.643Z")
needs_sample = pytest.mark.skipif(
    not (SAMPLE / "corridors.parquet").is_file(),
    reason=f"needs the local gold, with corridors, out of git: {SAMPLE}",
)
JSON_FILES = [
    "indicators.json",
    "reference.json",
    "routes.json",
    "statistics.json",
]


def _manifest(directory: pathlib.Path) -> dict:
    return json.loads((directory / "manifest.json").read_text("utf-8"))


def _files(directory: pathlib.Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in directory.iterdir()}


def _sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _decode(directory: pathlib.Path, hour: int) -> list[decoder.DecodedTrip]:
    data = (directory / f"trips-{hour:02d}.bin.gz").read_bytes()
    return decoder.decode(data, _manifest(directory)["bounds"])


def _assert_expected(found: list[decoder.DecodedTrip], expected: list[dict]):
    half = {
        "lons": (example.BOUNDS["east"] - example.BOUNDS["west"]) / 131_070,
        "lats": (example.BOUNDS["north"] - example.BOUNDS["south"]) / 131_070,
    }
    assert len(found) == len(expected)
    for trip, answer in zip(found, expected, strict=True):
        assert trip.route_index == answer["route_index"]
        assert trip.seconds == answer["seconds"]
        assert trip.flags == answer["flags"]
        for axis, tolerance in half.items():
            assert getattr(trip, axis) == pytest.approx(
                answer[axis], rel=0, abs=tolerance + 1e-11
            )


def test_hour_in_two_parts_has_the_expected_points(tmp_path):
    directory = example.export_example(tmp_path)
    _assert_expected(_decode(directory, 17), example.EXPECTED["trips"])


def test_trip_across_the_turn_is_in_both_hours_with_slack(tmp_path):
    directory = example.export_example(tmp_path)
    assert _decode(directory, 17)[0].seconds == [3180, 3210, 3210, 3240, 3330]
    # The one that pauses for 19 h is also there, on its way.
    assert [t.seconds for t in _decode(directory, 18)] == [
        # All of it: the slack goes back to 3120.
        [3180, 3210, 3210, 3240, 3330, 3390],
        [1500, 71_700],
    ]


def test_trips_that_cross_the_window_begin_and_end_at_its_edges(
    tmp_path, monkeypatch
):
    day = 86_400
    crossing = [
        # Stands at a terminal from before the start.
        (1, 0, [(-600, -46.59, -23.54, 0.0), (900, -46.59, -23.54, 0.0)]),
        # Jumps across the start: it waits where it was.
        (2, 0, [(-5, -46.60, -23.55, 1000.0), (40, -46.64, -23.59, 7000.0)]),
        # Half of the way done at the end, 400 s after the last reading.
        (
            3,
            1,
            [
                (day - 400 + 0.643, -46.70, -23.60, 0.0),
                (day + 400 + 0.643, -46.706, -23.606, 2000.0),
            ],
        ),
    ]
    monkeypatch.setattr(example, "TRIPS", crossing)
    stand, jump, end = _decode(example.export_example(tmp_path), 17)
    assert (stand.seconds, stand.flags) == ([0, 900], [1, 1])
    assert (jump.seconds, jump.flags) == ([0, 40], [0, 2])
    assert jump.lons == pytest.approx([-46.60, -46.64], abs=1e-5)
    # The second in which the last part ends, as a point after any hour.
    assert (end.seconds, end.flags) == ([day - 399, day + 1], [1, 0])
    assert end.lats == pytest.approx([-23.60, -23.603], abs=1e-5)


def test_the_folder_has_the_files_and_the_manifest_covers_them(tmp_path):
    directory = example.export_example(tmp_path)
    assert directory == tmp_path / "site" / example.RUN_ID
    trips = [f"trips-{hour:02d}.bin.gz" for hour in range(24)]
    manifest = _manifest(directory)
    names = [entry["file"] for entry in manifest["files"]]
    assert names == trips + JSON_FILES
    assert set(_files(directory)) == {*names, "manifest.json"}
    for entry in manifest["files"]:
        path = directory / entry["file"]
        assert entry["size_bytes"] == path.stat().st_size
        assert entry["sha256"] == _sha256(path)


def test_manifest_describes_the_run(tmp_path):
    manifest = _manifest(example.export_example(tmp_path))
    assert manifest["run_id"] == example.RUN_ID
    assert manifest["generated_at"] == "2026-12-23T12:00:00Z"
    assert manifest["window"] == {
        "start": "2026-12-21T20:05:00.396000Z",
        "end": "2026-12-22T20:05:00.643000Z",
    }
    assert manifest["time_origin"] == "2026-12-21T20:05:00Z"
    assert manifest["time_zone"] == "America/Sao_Paulo"
    assert manifest["bounds"] == example.BOUNDS
    hour = manifest["files"][17]
    assert hour["hour"] == 17
    assert hour["intervals"] == example.EXPECTED["intervals"]
    assert hour["trips"] == 6
    assert hour["points"] == 23


def test_manifest_has_the_gold_as_the_source(tmp_path):
    source = _manifest(example.export_example(tmp_path))["source"]
    gold = tmp_path / "gold" / example.RUN_ID / "manifest.json"
    assert source["sha256"] == _sha256(gold)
    assert source["manifest"] == json.loads(gold.read_text())


def test_routes_are_in_the_order_of_the_index(tmp_path):
    directory = example.export_example(tmp_path)
    routes = json.loads((directory / "routes.json").read_text("utf-8"))
    assert routes == {
        "routes": [
            {
                "route_id": "1000-10",
                "direction_id": 0,
                "headsign": "Term. Lapa",
            },
            {"route_id": "2000-10", "direction_id": 1, "headsign": None},
        ]
    }


def test_routes_have_tidy_headsigns(tmp_path, monkeypatch):
    route = ("1000-10", 0, 10_000.0, "Cem. Da áGua ")
    monkeypatch.setattr(example, "ROUTES", [route, example.ROUTES[1]])
    directory = example.export_example(tmp_path)
    routes = json.loads((directory / "routes.json").read_text("utf-8"))
    headsigns = [entry["headsign"] for entry in routes["routes"]]
    assert headsigns == ["Cem. da Água", None]


def test_only_the_date_changes_between_two_exports(tmp_path):
    first = _files(example.export_example(tmp_path))
    later = example.NOW + dt.timedelta(days=1)
    second = _files(example.export_example(tmp_path, now=later))
    manifests = [json.loads(f.pop("manifest.json")) for f in (first, second)]
    assert first == second
    dates = [manifest.pop("generated_at") for manifest in manifests]
    assert dates[0] != dates[1]
    assert manifests[0] == manifests[1]


@pytest.mark.parametrize("has_previous", [False, True])
def test_a_failure_leaves_no_folder_that_looks_whole(
    tmp_path, monkeypatch, has_previous
):
    before = _files(example.export_example(tmp_path)) if has_previous else {}

    def fail(*_args: object) -> None:
        raise OSError("disk full")

    # The last file before the manifest.
    monkeypatch.setattr(export.reference, "write_reference", fail)
    with pytest.raises(OSError, match="disk full"):
        example.export_example(tmp_path)
    left = [path.name for path in (tmp_path / "site").iterdir()]
    assert left == ([example.RUN_ID] if has_previous else [])
    if has_previous:
        assert _files(tmp_path / "site" / example.RUN_ID) == before


def test_gold_that_does_not_match_its_manifest_is_an_error(tmp_path):
    directory = example.write_gold(tmp_path / "gold")
    path = directory / "route_directions.parquet"
    pq.write_table(pq.read_table(path).slice(0, 1), path)
    with pytest.raises(export.ExportError, match=r"route_directions.*manifest"):
        example.export_example(tmp_path)


def test_gold_of_another_run_is_an_error(tmp_path):
    directory = example.write_gold(tmp_path / "gold")
    example.write_gold_manifest(directory, "another-run")
    with pytest.raises(export.ExportError, match="another-run"):
        example.export_example(tmp_path)


@pytest.mark.parametrize(
    ("table", "column"),
    [
        ("replay_trips", "distances_m"),
        ("route_directions", "shape_distances_m"),
    ],
)
def test_gold_without_the_new_columns_is_an_error(tmp_path, table, column):
    directory = example.write_gold(tmp_path / "gold")
    path = directory / f"{table}.parquet"
    pq.write_table(pq.read_table(path).drop_columns([column]), path)
    example.write_gold_manifest(directory)
    with pytest.raises(ValueError, match=rf"{table}.*{column}"):
        example.export_example(tmp_path)


def test_trip_of_a_route_that_is_not_in_the_gold_is_an_error(tmp_path):
    directory = example.write_gold(tmp_path / "gold")
    path = directory / "route_directions.parquet"
    pq.write_table(pq.read_table(path).slice(0, 1), path)
    example.write_gold_manifest(directory)
    with pytest.raises(ValueError, match="2000-10"):
        example.export_example(tmp_path)


def _export_window(tmp_path, window):
    directory = example.write_gold(tmp_path / "gold")
    example.write_gold_manifest(directory, window=window)
    return example.export_example(tmp_path)


def test_window_without_any_point_is_an_error(tmp_path):
    window = {"start": "2025-12-21T20:05:00Z", "end": "2025-12-22T20:05:00Z"}
    with pytest.raises(export.ExportError, match="no point"):
        _export_window(tmp_path, window)


def test_window_can_have_any_number_of_decimals(tmp_path):
    window = {
        "start": "2026-12-21T17:05:00.5-03:00",
        "end": "2026-12-22T20:05:00.123456789Z",
    }
    found = _manifest(_export_window(tmp_path, window))["window"]
    assert found == {
        "start": "2026-12-21T20:05:00.500000Z",
        "end": "2026-12-22T20:05:00.123456Z",
    }


@pytest.mark.parametrize("window", [None, {"start": "2026-12-21T20:05:00Z"}])
def test_gold_without_the_window_says_what_to_run(tmp_path, window):
    with pytest.raises(
        export.ExportError, match=r"window.*peabiru export-gold"
    ):
        _export_window(tmp_path, window)
    assert not (tmp_path / "site").exists()


@pytest.mark.parametrize(
    ("start", "problem"),
    [
        ("2027-01-01T00:00:00Z", "after it begins"),
        ("2026-12-21T17:05:00", "time zone"),
        ("yesterday", "yesterday"),
    ],
)
def test_wrong_window_is_an_error(tmp_path, start, problem):
    window = {"start": start, "end": example.WINDOW["end"]}
    with pytest.raises(export.ExportError, match=problem):
        _export_window(tmp_path, window)


@pytest.mark.parametrize("run_id", ["../example-run", "", "a/b", "x.partial"])
def test_run_id_that_cannot_name_a_folder_is_an_error(tmp_path, run_id):
    example.write_gold(tmp_path / "gold")
    with pytest.raises(export.ExportError, match="run id"):
        export.export_replay(run_id, tmp_path / "gold", tmp_path / "site")


def test_the_example_of_the_site_is_what_the_code_writes(tmp_path):
    """If the format changed, run ``python tests/replay/example.py``."""
    directory = example.export_example(tmp_path)
    fixture = example.FIXTURES / example.EXAMPLE_FILE
    written = (directory / example.EXAMPLE_FILE).read_bytes()
    assert fixture.read_bytes() == written
    expected = example.FIXTURES / example.EXPECTED_FILE
    assert expected.read_text("utf-8") == example.expected_text()


def _run(tmp_path: pathlib.Path):
    folders = {"--gold-dir": "gold", "--out-dir": "site"}
    options = [f"{k}={tmp_path / v}" for k, v in folders.items()]
    return typer.testing.CliRunner().invoke(
        cli.app, ["export-replay", example.RUN_ID, *options]
    )


def test_the_command_shows_what_it_wrote(tmp_path):
    example.write_gold(tmp_path / "gold")
    result = _run(tmp_path)
    assert result.exit_code == 0, result.output
    manifest = _manifest(tmp_path / "site" / example.RUN_ID)
    assert "trips-17.bin.gz" in result.output
    total = sum(entry["size_bytes"] for entry in manifest["files"])
    assert f"total {total} bytes" in result.output


def test_the_command_without_the_gold_is_a_clear_error(tmp_path):
    result = _run(tmp_path)
    assert result.exit_code == 1
    assert "peabiru export-replay: " in result.output
    assert not (tmp_path / "site").exists()


# Every reading, in the window or not, with the flags as the speed model of
# the gold has them: out of the ends below least(500, 0.10 * length_m) or above
# the same at the other side, and too fast above 120 km/h along the route.
_POINTS = """
with points as (
    select
        trip_key, route_id, direction_id,
        generate_subscripts(instants, 1) as i,
        unnest(instants) as instant,
        unnest(lons) as lon,
        unnest(lats) as lat,
        unnest(distances_m) as d
    from read_parquet('{gold}/replay_trips.parquet')
),
routes as (
    select
        *,
        row_number() over (order by route_id, direction_id) - 1 as route_index,
        least(500, 0.10::double * length_m) as cut_m
    from read_parquet('{gold}/route_directions.parquet')
),
readings as (
    select
        trip_key,
        route_index,
        i,
        epoch_us(instant) / 1e6
            - epoch('2026-12-18 16:14:09'::timestamp) as secs,
        lon,
        lat,
        d,
        not (d >= cut_m and d <= length_m - cut_m) as is_terminal
    from points join routes using (route_id, direction_id)
)
select
    trip_key,
    route_index,
    secs,
    lon,
    lat,
    is_terminal::int + 2 * coalesce(
        abs(d - lag(d) over trip) * 3.6 > 120 * (secs - lag(secs) over trip),
        false
    )::int as flags
from readings
window trip as (partition by trip_key order by i)
order by trip_key, i
"""


def _find_expected(
    trip: list[tuple], begin: int, stop: int, window_begin: float
) -> tuple[list[tuple], int, int, bool, int] | None:
    """Finds what the file of an hour should have of a trip, if anything.

    Returns:
        The trip, its first reading in the file, the one after the last, if it
        has a point at the start of the window, that is not a reading, and how
        many readings it has inside the hour.
    """
    seconds = [row[2] for row in trip]
    cut = bisect.bisect_left(seconds, window_begin)
    first = max(bisect.bisect_left(seconds, begin), cut)
    last = bisect.bisect_left(seconds, stop)
    if first == last and (first == 0 or last == len(trip)):
        return None
    slack = max(bisect.bisect_left(seconds, begin - 180), cut)
    # It was already running when the window began, and the slack goes back to
    # there.
    has_edge = 0 < cut == slack
    return trip, slack, last, has_edge, last - first


def _is_on_the_way(
    trip: decoder.DecodedTrip, before: tuple, after: tuple, line: list[tuple]
) -> bool:
    """Tells if a trip begins between two readings, or before their jump."""
    first = np.array([trip.lons[0], trip.lats[0]])
    ends = np.array([before[3:5], after[3:5]])
    if after[5] & 2 or (ends[0] == ends[1]).all():
        return np.abs(first - ends[0]).max() < 1e-5
    # The trail is up to 15 m from the shape. The few readings that are not on
    # the shape have a straight line, which is fine too.
    meters = np.array([111_195 * math.cos(math.radians(-23.55)), 111_195])
    here = shapely.Point(first * meters)
    ways = [shapely.LineString(np.array(way) * meters) for way in (ends, line)]
    return min(way.distance(here) for way in ways) < 17


def _find_readings(
    trip: decoder.DecodedTrip, readings: list[tuple], half: tuple[float, float]
) -> list[int]:
    """Finds where the readings are in the trip, in the same order."""
    places = []
    points = zip(trip.seconds, trip.lons, trip.lats, trip.flags, strict=True)
    for place, (secs, lon, lat, flags) in enumerate(points):
        if len(places) == len(readings):
            break
        _, _, *reading = readings[len(places)]
        if (
            secs == reading[0]
            and abs(lon - reading[1]) <= half[0]
            and abs(lat - reading[2]) <= half[1]
            and flags == reading[3]
        ):
            places.append(place)
    return places


@needs_sample
def test_sample_decodes_to_the_readings_of_the_gold_and_the_shape(tmp_path):
    start, end = SAMPLE_WINDOW
    directory = export.export_replay(
        SAMPLE.name,
        SAMPLE.parent,
        tmp_path,
    ).directory
    query = _POINTS.format(gold=SAMPLE)
    rows = duckdb.sql(query).fetchall()
    trips = [list(g) for _, g in itertools.groupby(rows, key=lambda r: r[0])]
    shapes = duckdb.sql(
        "select shape_lons, shape_lats from "
        f"read_parquet('{SAMPLE}/route_directions.parquet') "
        "order by route_id, direction_id"
    ).fetchall()

    manifest = _manifest(directory)
    assert manifest["source"]["manifest"]["window"] == {
        "start": start,
        "end": end,
    }
    box = manifest["bounds"]
    half = (
        (box["east"] - box["west"]) / 131_070 + 1e-11,
        (box["north"] - box["south"]) / 131_070 + 1e-11,
    )

    def step(lon: float, lat: float) -> tuple[int, int]:
        return (
            math.floor((lon - box["west"]) / (2 * half[0] - 2e-11) + 0.5),
            math.floor((lat - box["south"]) / (2 * half[1] - 2e-11) + 0.5),
        )

    vertices = [
        {step(*vertex) for vertex in zip(lons, lats, strict=True)}
        for lons, lats in shapes
    ]
    lines = [list(zip(*shape, strict=True)) for shape in shapes]
    # Since 13:14:09, in São Paulo. The window begins 0.396 s later, and no
    # reading is after its end.
    window_begin, window_end = 0.396, 7190.643
    assert max(row[2] for row in rows) < window_end
    hours = {13: (0, 2751), 14: (2751, 6351), 15: (6351, 7191)}
    assert {
        f["hour"]: tuple(f["intervals"][0].values())
        for f in manifest["files"]
        if "hour" in f
    } == hours
    inside = 0
    added = 0
    at_the_start = 0
    for hour, (begin, stop) in hours.items():
        expected = []
        for trip in trips:
            answer = _find_expected(trip, begin, stop, window_begin)
            if answer is not None:
                expected.append(answer)
                inside += answer[-1]
        found = _decode(directory, hour)
        assert len(found) == len(expected)
        for trip, answer in zip(found, expected, strict=True):
            whole, slack, last, has_edge, _ = answer
            assert trip.route_index == whole[0][1]
            # The point before the slack and the one after the hour can be
            # vertices, so the reading there may not have come.
            if has_edge:
                line = lines[trip.route_index]
                assert trip.seconds[0] == 0
                assert _is_on_the_way(trip, *whole[slack - 1 : slack + 1], line)
                at_the_start += begin == 0
            else:
                assert slack == 0 or trip.seconds[0] <= begin - 180
            assert last == len(whole) or trip.seconds[-1] >= stop
            readings = whole[slack:last]
            places = _find_readings(trip, readings, half)
            assert len(places) == len(readings)
            others = set(range(len(trip.seconds))) - set(places)
            others -= {0, len(trip.seconds) - 1}
            added += len(others)
            assert {
                step(trip.lons[i], trip.lats[i]) for i in others
            } <= vertices[trip.route_index]
    # Each reading of the window is inside one hour, and only one.
    assert inside == sum(row[2] >= window_begin for row in rows)
    assert at_the_start == 9203
    assert added > 300_000
