"""Tests for the steps before the encoding: read, window, ends and hours."""

import datetime as dt
import pathlib
import re

import numpy as np
import pytest

from peabiru.replay import trips

UTC = dt.UTC
ROOT = pathlib.Path(__file__).parents[2]


def _trips(*seconds: list[float]) -> trips.Trips:
    """Trips of route 0, where the longitude is the number of the point."""
    flat = np.concatenate([np.array(s, dtype=float) for s in seconds])
    count = len(flat)
    return trips.Trips(
        offsets=np.cumsum([0, *(len(s) for s in seconds)]),
        route_index=np.arange(len(seconds)),
        seconds=flat,
        lons=np.arange(count, dtype=float),
        lats=np.zeros(count),
        distances_m=np.zeros(count),
        flags=np.zeros(count, dtype=np.uint8),
    )


def _seconds(found: trips.Trips) -> dict[int, list[float]]:
    """The seconds of each trip, by the route that tells it apart."""
    parts = np.split(found.seconds, found.offsets[1:-1])
    return {
        int(route): part.tolist()
        for route, part in zip(found.route_index, parts, strict=False)
    }


def test_window_drops_points_outside_and_the_trips_left_empty():
    before, inside, across = [1, 2], [10, 15], [5, 9.9, 10, 19.9, 20, 25]
    found = trips.cut_window(_trips(before, inside, across), 10, 20)
    # The start counts and the end does not, as in the hours.
    assert _seconds(found) == {1: [10, 15], 2: [10, 19.9]}
    assert found.lons.tolist() == [2, 3, 6, 7]


def test_hour_keeps_three_minutes_before_it_and_one_point_after():
    # The color of a bus at the turn needs its last 180 s, whole.
    trip = [700, 750, 819.9, 820, 830, 990, 1010, 1100, 1999, 2000, 2010]
    assert _seconds(trips.cut_part(_trips(trip), 1000, 2000)) == {
        0: [819.9, 820, 830, 990, 1010, 1100, 1999, 2000]
    }


def test_point_on_the_turn_is_of_the_next_hour_and_slack_of_the_first():
    whole = _trips([700, 1000, 1010])
    assert _seconds(trips.cut_part(whole, 0, 1000)) == {0: [700, 1000]}
    assert _seconds(trips.cut_part(whole, 1000, 2000)) == {0: [700, 1000, 1010]}


def test_trip_without_a_reading_in_the_hour_but_on_both_sides_stays():
    crossing, over, later = [500, 950, 2050], [950, 960], [2000, 2050]
    found = trips.cut_part(_trips(crossing, over, later), 1000, 2000)
    assert _seconds(found) == {0: [500, 950, 2050]}


def test_cutting_an_hour_without_trips_gives_none():
    found = trips.cut_part(_trips([1, 2]), 100, 200)
    assert found.offsets.tolist() == [0]
    assert len(found.seconds) == 0


@pytest.mark.parametrize(
    ("length_m", "cut_m"),
    [(12_000.0, 500.0), (5_000.0, 500.0), (4_000.0, 400.0)],
)
def test_ends_use_the_inequality_of_the_speed_model(length_m, cut_m):
    far = length_m - cut_m
    distances = [
        0.0,
        np.nextafter(cut_m, 0),
        cut_m,
        length_m / 2,
        far,
        np.nextafter(far, length_m),
        length_m,
    ]
    whole = _trips(list(range(7)))
    whole.distances_m[:] = distances
    whole.flags[:] = 2
    marked = trips.mark_terminals(whole, np.array([length_m]))
    # Exactly at the limit is still in the speed, so it is not an end. The
    # other bit stays.
    assert marked.flags.tolist() == [3, 3, 2, 2, 2, 3, 3]


def test_ends_use_the_length_of_each_route():
    whole = _trips([0, 1], [0, 1])
    whole.distances_m[:] = 300
    marked = trips.mark_terminals(whole, np.array([10_000.0, 2_000.0]))
    assert marked.flags.tolist() == [1, 1, 0, 0]


def test_limits_are_the_ones_of_the_gold():
    text = (ROOT / "dbt" / "dbt_project.yml").read_text("utf-8")
    found = dict(re.findall(r"(terminal_cut_\w+): ([\d.]+)", text))
    assert float(found["terminal_cut_m"]) == trips.TERMINAL_CUT_M
    assert float(found["terminal_cut_share"]) == trips.TERMINAL_CUT_SHARE


def test_full_day_has_one_hour_in_two_parts():
    origin = dt.datetime(2026, 12, 21, 20, 5, tzinfo=UTC)
    parts = trips.hour_parts(origin, 86_400.643)
    assert list(parts) == list(range(24))
    # 17:05 to 18:00, and 17:00 to 17:05 of the next day.
    assert parts[17] == [(0, 3300), (86_100, 86_401)]
    assert parts[18] == [(3300, 6900)]
    assert parts[0] == [(24_900, 28_500)]
    assert parts[16] == [(82_500, 86_100)]


def test_window_that_ends_on_the_turn_does_not_open_another_hour():
    origin = dt.datetime(2026, 12, 21, 20, 0, tzinfo=UTC)
    assert trips.hour_parts(origin, 3600) == {17: [(0, 3600)]}
