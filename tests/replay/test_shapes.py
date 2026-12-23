"""Tests for the trail along the shape.

The shapes are drawn in meters on a corner of the city, so every distance has
a known answer.
"""

import pathlib
import re

import numpy as np
import pandas as pd
import pytest

from peabiru.replay import shapes
from peabiru.replay import trips

ROOT = pathlib.Path(__file__).parents[2]
LON, LAT = -46.6, -23.55
M_PER_LAT = 111_195.0
M_PER_LON = M_PER_LAT * np.cos(np.radians(LAT))

# East 400 m, north 300 m and east again 400 m.
CORNERS = [(0, 0), (400, 0), (400, 300), (800, 300)]


def _shape(*vertices: list[tuple[float, float]]) -> shapes.Shapes:
    """One route direction for each list of vertices, in meters."""
    rows = []
    for line in vertices:
        x, y = np.array(line, dtype=float).T
        steps = np.hypot(np.diff(x), np.diff(y))
        rows.append(
            {
                "shape_lons": LON + x / M_PER_LON,
                "shape_lats": LAT + y / M_PER_LAT,
                "shape_distances_m": np.concatenate([[0], np.cumsum(steps)]),
            }
        )
    return shapes.read_shapes(pd.DataFrame(rows))


def _trips(*readings: list[tuple[float, float, float, float]]) -> trips.Trips:
    """Trips of ``(second, x, y, distance)``, each of the route of its place."""
    flat = np.array([p for trip in readings for p in trip], dtype=float)
    return trips.Trips(
        offsets=np.cumsum([0, *(len(trip) for trip in readings)]),
        route_index=np.arange(len(readings)),
        seconds=flat[:, 0],
        lons=LON + flat[:, 1] / M_PER_LON,
        lats=LAT + flat[:, 2] / M_PER_LAT,
        distances_m=flat[:, 3],
        flags=np.zeros(len(flat), dtype=np.uint8),
    )


def _points(found: trips.Trips) -> list[tuple[float, ...]]:
    """``(second, x, y, distance, flags)`` of each point, rounded."""
    x = (found.lons - LON) * M_PER_LON
    y = (found.lats - LAT) * M_PER_LAT
    columns = [found.seconds, x, y, found.distances_m, found.flags]
    # Without the negative zeros.
    rows = (np.column_stack(columns).round(3) + 0.0).tolist()
    return [tuple(row) for row in rows]


def test_the_corners_between_two_readings_come_in_at_their_time():
    # 900 m in 90 s, from 100 m to 1000 m: 10 m/s.
    whole = _trips([(1000, 100, 0, 100), (1090, 700, 300, 1000)])
    found = shapes.follow_shapes(whole, _shape(CORNERS))
    assert _points(found) == [
        (1000, 100, 0, 100, 0),
        (1030, 400, 0, 400, 0),
        (1060, 400, 300, 700, 0),
        (1090, 700, 300, 1000, 0),
    ]
    assert found.offsets.tolist() == [0, 4]


def test_the_edge_of_the_window_is_on_the_street():
    # At 45 s the bus is half way up the block, not on the straight line.
    whole = _trips([(1000, 100, 0, 100), (1090, 700, 300, 1000)])
    found = shapes.follow_shapes(whole, _shape(CORNERS))
    assert _points(trips.cut_window(found, 1045, 1100)) == [
        (1045, 400, 150, 550, 0),
        (1060, 400, 300, 700, 0),
        (1090, 700, 300, 1000, 0),
    ]


def test_a_step_back_takes_the_corners_in_the_other_order():
    whole = _trips([(0, 400, 300, 700), (45, 300, 0, 300)])
    found = shapes.follow_shapes(whole, _shape(CORNERS))
    assert _points(found) == [
        (0, 400, 300, 700, 0),
        (33.75, 400, 0, 400, 0),
        (45, 300, 0, 300, 0),
    ]


@pytest.mark.parametrize(("bulge_m", "count"), [(14.9, 2), (15.1, 3)])
def test_only_vertices_that_leave_the_line_come_in(bulge_m, count):
    line = [(0, 0), (200, bulge_m), (400, 0)]
    length = 2 * np.hypot(200, bulge_m)
    whole = _trips([(0, 0, 0, 0), (60, 400, 0, length)])
    found = shapes.follow_shapes(whole, _shape(line))
    assert len(found.seconds) == count


def test_a_vertex_on_the_line_stays_out_but_not_if_the_trail_leaves_it():
    # (300, 0) is on the straight line between the readings, but the trail
    # goes up at (400, 0) only: without it, it would cut the block.
    line = [(0, 0), (300, 0), (400, 0), (400, 100), (500, 100), (500, 0)]
    line.append((900, 0))
    whole = _trips([(0, 0, 0, 0), (110, 900, 0, 1100)])
    found = shapes.follow_shapes(whole, _shape(line))
    assert [p[1:3] for p in _points(found)] == [
        (0, 0),
        (400, 0),
        (400, 100),
        (500, 100),
        (500, 0),
        (900, 0),
    ]


def test_a_loop_of_the_road_is_followed():
    # Around a ramp: 700 m of shape for 200 m in a straight line.
    ramp = [(0, 0), (200, 0), (200, 200), (50, 200), (50, 50), (200, 50)]
    distance = 200 + 200 + 150 + 150 + 150
    whole = _trips([(0, 0, 0, 0), (90, 200, 50, distance)])
    found = shapes.follow_shapes(whole, _shape([*ramp, (600, 50)]))
    assert [p[1:3] for p in _points(found)] == ramp


def test_a_bus_that_stands_where_the_shape_passes_twice_stays_there():
    # 300 m out and back: 100 and 500 are the same place.
    there_and_back = [(0, 0), (300, 0), (0, 0)]
    whole = _trips([(0, 100, 0, 100), (60, 100, 0, 500)])
    found = shapes.follow_shapes(whole, _shape(there_and_back))
    assert _points(found) == [(0, 100, 0, 100, 0), (60, 100, 0, 500, 0)]


@pytest.mark.parametrize(("ahead_m", "count"), [(99, 2), (101, 3)])
def test_a_way_much_longer_than_the_straight_line_is_not_followed(
    ahead_m, count
):
    # 500 m of shape: five times 100 m is the limit.
    line = [(0, 0), (0, 300), (0, 0)]
    whole = _trips([(0, 0, 0, 0), (60, ahead_m, 0, 500)])
    found = shapes.follow_shapes(whole, _shape(line))
    assert len(found.seconds) == count
    assert not found.flags.any()


# 300 m in 9 s is 120 km/h.
@pytest.mark.parametrize(
    ("seconds", "is_break"), [(9.0, False), (8.999, True), (1.0, True)]
)
@pytest.mark.parametrize("is_back", [False, True])
def test_a_jump_breaks_the_trail_at_the_point_after_it(
    seconds, is_break, is_back
):
    ends = [(250, 0, 250), (400, 150, 550)]
    if is_back:
        ends.reverse()
    readings = [
        (100, *ends[0]),
        (100 + seconds, *ends[1]),
        (300, *ends[1]),
    ]
    found = shapes.follow_shapes(_trips(readings), _shape(CORNERS))
    flags = found.flags.tolist()
    # Exactly at the limit still counts in the speed of the gold.
    assert flags == ([0, trips.TRAIL_BREAK, 0] if is_break else [0, 0, 0, 0])


def test_the_first_point_of_a_trip_is_not_after_the_last_of_another():
    first = [(0, 0, 0, 0), (60, 400, 0, 400)]
    other = [(61, 800, 300, 1100), (62, 800, 300, 1100)]
    found = shapes.follow_shapes(
        _trips(first, other, first), _shape(CORNERS, CORNERS, CORNERS)
    )
    assert found.offsets.tolist() == [0, 2, 4, 6]
    assert not found.flags.any()


def test_each_trip_takes_the_vertices_of_its_route():
    straight = [(0, 0), (900, 0)]
    trip = [(0, 100, 0, 100), (90, 700, 300, 1000)]
    along = [(0, 100, 0, 100), (90, 700, 0, 700)]
    found = shapes.follow_shapes(
        _trips(trip, along, trip), _shape(CORNERS, straight, CORNERS)
    )
    assert found.offsets.tolist() == [0, 4, 6, 10]
    assert found.route_index.tolist() == [0, 1, 2]
    assert _points(found)[:4] == _points(found)[6:]


def test_the_size_of_the_block_changes_nothing(monkeypatch):
    trip = [(0, 100, 0, 100), (90, 700, 300, 1000), (120, 400, 300, 700)]
    trip.append((160, 100, 0, 100))
    whole, shape = _trips(trip, trip), _shape(CORNERS, CORNERS)
    expected = _points(shapes.follow_shapes(whole, shape))
    assert len(expected) == 14
    for size in (1, 2, 6):
        monkeypatch.setattr(shapes, "_BLOCK", size)
        assert _points(shapes.follow_shapes(whole, shape)) == expected


def test_a_reading_on_a_vertex_does_not_repeat_it():
    whole = _trips([(0, 400, 0, 400), (30, 400, 300, 700)])
    found = shapes.follow_shapes(whole, _shape(CORNERS))
    assert len(found.seconds) == 2


def test_trips_of_one_point_stay_as_they_are():
    whole = _trips([(0, 0, 0, 0)], [(5, 400, 0, 400)])
    found = shapes.follow_shapes(whole, _shape(CORNERS, CORNERS))
    assert _points(found) == _points(whole)
    assert found.offsets.tolist() == [0, 1, 2]


@pytest.mark.parametrize(
    "broken",
    [
        {"shape_lats": [LAT]},
        {"shape_distances_m": [0.0, 0.0]},
        {"shape_distances_m": [10.0, 5.0]},
    ],
)
def test_a_shape_that_does_not_line_up_is_an_error(broken):
    row = {
        "shape_lons": [LON, LON + 0.01],
        "shape_lats": [LAT, LAT],
        "shape_distances_m": [0.0, 1000.0],
    }
    with pytest.raises(ValueError, match="shape"):
        shapes.read_shapes(pd.DataFrame([row, row | broken]))


def test_the_speed_limit_is_the_one_of_the_gold():
    text = (ROOT / "dbt" / "dbt_project.yml").read_text("utf-8")
    [limit] = re.findall(r"max_speed_kmh: ([\d.]+)", text)
    assert float(limit) == shapes.MAX_SPEED_KMH
