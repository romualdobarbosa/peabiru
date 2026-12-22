"""Tests for the format of ``trips-HH.bin.gz``."""

import gzip

import hypothesis
import hypothesis.strategies as st
import numpy as np
import pytest

from peabiru.replay import binary
from peabiru.replay import trips
from replay import decoder

BOUNDS = binary.SAO_PAULO
AS_DICT = {
    "west": BOUNDS.west,
    "south": BOUNDS.south,
    "east": BOUNDS.east,
    "north": BOUNDS.north,
}
HALF_X = (BOUNDS.east - BOUNDS.west) / 65535 / 2
HALF_Y = (BOUNDS.north - BOUNDS.south) / 65535 / 2
# Of the float64 arithmetic, a millionth of the step.
SLOP = 1e-11

Point = tuple[float, float, float]


def _trips(*points: list[Point], flags: int = 0) -> trips.Trips:
    flat = [point for trip in points for point in trip]
    seconds, lons, lats = np.array(flat, dtype=float).reshape(-1, 3).T
    return trips.Trips(
        offsets=np.cumsum([0, *(len(trip) for trip in points)]),
        route_index=np.arange(len(points)) + 7,
        seconds=seconds,
        lons=lons,
        lats=lats,
        distances_m=np.zeros(len(flat)),
        flags=np.full(len(flat), flags, dtype=np.uint8),
    )


def _round_trip(*points: list[Point]) -> list[decoder.DecodedTrip]:
    data = binary.encode(_trips(*points), BOUNDS)
    found = decoder.decode(data, AS_DICT)
    assert len(found) == len(points)
    for number, (trip, original) in enumerate(zip(found, points, strict=True)):
        assert trip.route_index == number + 7
        assert trip.seconds == [p[0] for p in original]
        for lon, lat, (_, x, y) in zip(
            trip.lons, trip.lats, original, strict=True
        ):
            assert abs(lon - x) <= HALF_X + SLOP
            assert abs(lat - y) <= HALF_Y + SLOP
    return found


def test_corners_of_the_box_come_back_exactly():
    west, south = BOUNDS.west, BOUNDS.south
    east, north = BOUNDS.east, BOUNDS.north
    corners = [(west, south), (east, north), (west, north), (east, south)]
    [trip] = _round_trip([(i, *c) for i, c in enumerate(corners)])
    assert trip.lons == pytest.approx([c[0] for c in corners], abs=SLOP)
    assert trip.lats == pytest.approx([c[1] for c in corners], abs=SLOP)


_POINT = st.tuples(
    st.integers(0, 200_000),
    st.floats(BOUNDS.west, BOUNDS.east),
    st.floats(BOUNDS.south, BOUNDS.north),
)
_TRIP = st.lists(_POINT, min_size=1, max_size=8, unique_by=lambda p: p[0])


@hypothesis.given(st.lists(_TRIP, min_size=1, max_size=5))
def test_any_trip_comes_back_within_half_a_step(points):
    _round_trip(*(sorted(trip) for trip in points))


@pytest.mark.parametrize("pause", [65_535, 65_536, 70_200, 200_000])
def test_long_pauses_lose_nothing(pause):
    here = (-46.6, -23.6)
    _round_trip(
        [(5, *here), (10, *here)],
        [(5, *here), (5 + pause, *here), (9 + pause, *here)],
    )


def test_flags_come_back():
    data = binary.encode(_trips([(0, -46.6, -23.6)], flags=3), BOUNDS)
    assert decoder.decode(data, AS_DICT)[0].flags == [3]


def test_no_trips_is_a_valid_file():
    empty = trips.cut_part(_trips([(0, -46.6, -23.6)]), 10, 20)
    assert decoder.decode(binary.encode(empty, BOUNDS), AS_DICT) == []


@pytest.mark.parametrize(
    ("lon", "lat"),
    [
        (np.nextafter(BOUNDS.west, -100), -23.6),
        (np.nextafter(BOUNDS.east, 0), -23.6),
        (-46.6, np.nextafter(BOUNDS.south, -100)),
        (-46.6, np.nextafter(BOUNDS.north, 0)),
        (float("nan"), -23.6),
    ],
)
def test_point_outside_the_box_is_an_error(lon, lat):
    with pytest.raises(ValueError, match="outside the box"):
        binary.encode(_trips([(0, lon, lat)]), BOUNDS)


def test_time_that_goes_back_is_an_error():
    back = _trips([(10, -46.6, -23.6), (9, -46.6, -23.6)])
    with pytest.raises(ValueError, match="back in time"):
        binary.encode(back, BOUNDS)


def test_fraction_of_a_second_goes_to_the_nearest():
    data = binary.encode(
        _trips([(1.4, -46.6, -23.6), (2.5, -46.6, -23.6)]), BOUNDS
    )
    assert decoder.decode(data, AS_DICT)[0].seconds == [1, 3]


def test_gzip_has_no_date_and_no_name():
    data = binary.encode(_trips([(0, -46.6, -23.6)]), BOUNDS)
    assert data[:3] == b"\x1f\x8b\x08"
    assert data[3] == 0
    assert data[4:8] == bytes(4)
    assert gzip.decompress(data)[:4] == b"PBTR"
