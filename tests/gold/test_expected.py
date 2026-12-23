"""Tests for the independent account of the gold numbers.

The small cases have answers worked out by hand. The last ones run over the
whole 2-hour sample, which is not in git, and are skipped without it.
"""

from collections.abc import Mapping, Sequence
import pathlib

import hypothesis
import hypothesis.strategies
import pandas as pd
import pytest

from gold import expected

# 13:00 in São Paulo.
START = pd.Timestamp("2026-12-18T16:00:00Z")
MINUTE = 60
HOUR = 3600
# As the tables give the local date of START and of the day after.
DAY = pd.Timestamp("2026-12-18")
NEXT_DAY = pd.Timestamp("2026-12-19")

# Route "A" is 10 km long, so its ends are cut at 500 m. "short" is 2 km long
# and is cut at 10%, 200 m. "split" is one shape cut in two halves.
LENGTHS = {
    ("A", 0): 10_000.0,
    ("A", 1): 10_000.0,
    ("short", 0): 2_000.0,
    ("split", 0): 10_000.0,
    ("split", 1): 10_000.0,
}
ALL_DAY = dict.fromkeys(range(24), 600)

DATA = pathlib.Path(__file__).parents[2] / "data"
SAMPLE = DATA / "silver" / "amostra-2026-12-18"
# The GTFS of the sample. data/reference has the one of the latest collection.
REFERENCE = DATA / "reference-2026-12-18"
needs_sample = pytest.mark.skipif(
    not (SAMPLE.is_dir() and REFERENCE.is_dir()),
    reason=f"needs the local sample, out of git: {SAMPLE} and {REFERENCE}",
)


def _trip(  # noqa: PLR0913
    points: Sequence[tuple[float, float]],
    *,
    vehicle_id: str = "v1",
    trip_id: str | None = None,
    route_id: str = "A",
    direction_id: int = 0,
    corridors: Sequence[int | None] | None = None,
) -> pd.DataFrame:
    """One trip, from pairs of seconds after START and distance along."""
    seconds, distances = zip(*points, strict=True)
    return pd.DataFrame(
        {
            "trip_id": trip_id or f"{vehicle_id}-{seconds[0]}",
            "vehicle_id": vehicle_id,
            "route_id": route_id,
            "direction_id": direction_id,
            "captured_at": START + pd.to_timedelta(seconds, unit="s"),
            "distance_along_m": [float(d) for d in distances],
            "corridor_id": pd.array(
                corridors or [None] * len(points), dtype="Int64"
            ),
        }
    )


def _passing(
    seconds: float, vehicle_id: str, *, route_id: str = "A", direction_id=0
) -> pd.DataFrame:
    """A trip that passes the stop at 2,000 m at the given second."""
    return _trip(
        [(seconds - 10, 1900), (seconds + 10, 2100)],
        vehicle_id=vehicle_id,
        route_id=route_id,
        direction_id=direction_id,
    )


def _run(
    *trips: pd.DataFrame,
    stops: Sequence[float] = (2000,),
    scheduled: Mapping[int, int] | None = None,
) -> expected.Run:
    """A silver with these trips, the same stops in every route direction.

    ``scheduled`` is the headway by hour of direction 0 of every route.
    """
    keys = ["route_id", "direction_id"]
    return expected.Run(
        readings=pd.concat(trips, ignore_index=True),
        stops=pd.DataFrame(
            [
                (*key, sequence, f"s{sequence}", float(distance))
                for key in LENGTHS
                for sequence, distance in enumerate(stops, start=1)
            ],
            columns=[*keys, "stop_sequence", "stop_id", "distance_along_m"],
        ),
        route_directions=pd.DataFrame(
            [(*key, length) for key, length in LENGTHS.items()],
            columns=[*keys, "length_m"],
        ),
        split_points=pd.DataFrame({"route_id": ["split"]}),
        scheduled_headways=pd.DataFrame(
            [
                (route, 0, hour * HOUR, hour * HOUR + 3540, secs)
                for route in ("A", "short", "split")
                for hour, secs in (
                    ALL_DAY if scheduled is None else scheduled
                ).items()
            ],
            columns=[*keys, "start_secs", "end_secs", "headway_secs"],
        ),
    )


def _passed(result: expected.Waits) -> list[float]:
    """Seconds after START of each passage, in order."""
    passed_at = result.stop_passages["passed_at"].sort_values()
    return ((passed_at - START) / pd.Timedelta(seconds=1)).tolist()


# Speed.


def test_speed_is_total_distance_over_total_time():
    result = expected.speeds(
        _run(_trip([(0, 1000), (100, 2000), (400, 2500)]))
    ).route_speed_hourly

    assert result.to_dict("records") == [
        {
            "route_id": "A",
            "direction_id": 0,
            "local_date": DAY,
            "hour": 13,
            "distance_m": 1500,
            "duration_secs": 400,
            "movement_count": 2,
            "too_fast_count": 0,
            "speed_kmh": pytest.approx(13.5),
        }
    ]


def test_movements_do_not_join_two_trips():
    result = expected.speeds(
        _run(
            _trip([(0, 1000), (100, 2000)]),
            _trip([(200, 5000), (300, 5500)]),
        )
    ).route_speed_hourly

    assert result["distance_m"].tolist() == [1500]
    assert result["duration_secs"].tolist() == [200]


def test_movements_near_the_ends_are_left_out():
    # A reading at exactly 500 m from an end is not less than 500 m from it.
    points = [(0, 499), (100, 500), (200, 1500), (300, 9500), (400, 9501)]

    result = expected.speeds(_run(_trip(points))).route_speed_hourly

    assert result["movement_count"].tolist() == [1]
    assert result["too_fast_count"].tolist() == [1]  # 8 km in 100 s
    assert result["distance_m"].tolist() == [1000]


def test_a_shape_under_5_km_is_cut_at_10_percent():
    points = [(0, 199), (100, 200), (200, 1000), (300, 1800), (400, 1801)]

    result = expected.speeds(
        _run(_trip(points, route_id="short"))
    ).route_speed_hourly

    assert result["movement_count"].tolist() == [2]
    assert result["distance_m"].tolist() == [1600]


def test_movements_above_120_kmh_are_left_out_and_counted():
    # 1,000 m in 30 s is exactly 120 km/h; 1,001 m is above it.
    result = expected.speeds(
        _run(_trip([(0, 1000), (30, 2000), (60, 3001)]))
    ).route_speed_hourly

    assert result["movement_count"].tolist() == [1]
    assert result["too_fast_count"].tolist() == [1]
    assert result["speed_kmh"].tolist() == [pytest.approx(120)]


def test_going_back_above_120_kmh_is_left_out_too():
    # Back 1,000 m in 30 s is exactly 120 km/h; 1,001 m is above it.
    result = expected.speeds(
        _run(_trip([(0, 3001), (30, 2000), (60, 1000)]))
    ).route_speed_hourly

    assert result["movement_count"].tolist() == [1]
    assert result["too_fast_count"].tolist() == [1]
    assert result["distance_m"].tolist() == [-1000]


def test_an_hour_with_only_fast_movements_has_no_speed():
    result = expected.speeds(
        _run(_trip([(0, 1000), (10, 3000)]))
    ).route_speed_hourly

    assert result["too_fast_count"].tolist() == [1]
    assert result["movement_count"].tolist() == [0]
    assert result["distance_m"].tolist() == [0]
    assert result["speed_kmh"].isna().all()


def test_going_back_is_subtracted_from_the_distance():
    points = [(0, 1000), (100, 2000), (200, 1900), (300, 2900)]

    result = expected.speeds(_run(_trip(points))).route_speed_hourly

    assert result["movement_count"].tolist() == [3]
    assert result["distance_m"].tolist() == [1900]
    assert result["duration_secs"].tolist() == [300]


def test_a_movement_belongs_to_the_hour_of_its_second_reading():
    result = expected.speeds(
        _run(_trip([(HOUR - 50, 1000), (HOUR, 2000)]))
    ).route_speed_hourly

    assert result["hour"].tolist() == [14]


def test_a_movement_over_midnight_is_of_the_day_of_its_second_reading():
    midnight = 11 * HOUR
    trip = _trip(
        # 22:00 is already the next day in UTC, but not in São Paulo.
        [
            (midnight - 2 * HOUR - 100, 1000),
            (midnight - 2 * HOUR, 1100),
            (midnight - 50, 1300),
            (midnight, 1700),
        ]
    )

    result = expected.speeds(_run(trip))

    for rows in (result.route_speed_hourly, result.corridor_speed_hourly):
        assert rows["local_date"].tolist() == [DAY, DAY, NEXT_DAY]
        assert rows["hour"].tolist() == [22, 23, 0]
        assert rows["distance_m"].tolist() == [100, 200, 400]


def test_a_stand_of_30_minutes_is_left_out_of_the_speed():
    # Steps of 19 m are standing and of 20 m are not. The stand has 1,800 s.
    points = [(0, 1000), (100, 2000), (1000, 2019), (1900, 2000), (2000, 2020)]

    result = expected.speeds(_run(_trip(points)))

    for rows in (result.route_speed_hourly, result.corridor_speed_hourly):
        assert rows["movement_count"].tolist() == [2]
        assert rows["distance_m"].tolist() == [1020]
        assert rows["duration_secs"].tolist() == [200]


def test_a_stand_shorter_than_30_minutes_is_slowness():
    points = [(0, 1000), (100, 2000), (1000, 2000), (1899, 2000), (2000, 3000)]

    result = expected.speeds(_run(_trip(points))).route_speed_hourly

    assert result["duration_secs"].tolist() == [2000]


def test_two_short_stands_are_not_a_long_one():
    points = [(0, 1000), (1000, 1000), (1100, 2000), (2100, 2000)]

    result = expected.speeds(_run(_trip(points))).route_speed_hourly

    assert result["duration_secs"].tolist() == [2100]


def test_speed_keeps_the_same_hour_of_two_days_apart():
    result = expected.speeds(
        _run(
            _trip([(0, 1000), (100, 2000)]),
            _trip([(24 * HOUR, 1000), (24 * HOUR + 100, 1500)]),
        )
    )

    for rows in (result.route_speed_hourly, result.corridor_speed_hourly):
        assert rows["local_date"].tolist() == [DAY, NEXT_DAY]
        assert rows["hour"].tolist() == [13, 13]
        assert rows["distance_m"].tolist() == [1000, 500]


def test_a_movement_is_in_a_corridor_when_both_readings_are():
    trip = _trip(
        # Within 7, leaving it, outside, into 8, and from 8 right into 7.
        [
            (100 * i, d)
            for i, d in enumerate([1000, 1100, 1300, 1700, 2500, 4100])
        ],
        corridors=[7, 7, None, None, 8, 7],
    )

    result = expected.speeds(_run(trip))

    corridors = result.corridor_speed_hourly
    assert corridors["corridor_id"].isna().tolist() == [False, True]
    assert corridors["corridor_id"].tolist()[0] == 7
    assert corridors["distance_m"].tolist() == [100, 400]
    assert corridors["movement_count"].tolist() == [1, 1]
    assert result.route_speed_hourly["distance_m"].tolist() == [3100]


def test_rows_are_joined_by_adding_not_by_averaging():
    result = expected.speeds(
        _run(
            _trip([(0, 1000), (100, 2000)]),
            _trip([(0, 1000), (300, 2000)], vehicle_id="v2", direction_id=1),
        )
    ).route_speed_hourly

    # 36 and 12 km/h: 2 km in 400 s.
    assert expected.speed_kmh(result) == pytest.approx(18)


# Passages.


def test_a_passage_is_interpolated_between_the_two_readings():
    result = expected.waits(
        _run(_trip([(0, 1000), (100, 2000)]), stops=[1250, 2000, 2001])
    )

    assert _passed(result) == [25, 100]
    assert result.stop_passages["stop_sequence"].tolist() == [1, 2]


def test_a_stop_where_the_trip_starts_has_no_passage():
    result = expected.waits(
        _run(_trip([(0, 1000), (100, 2000)]), stops=[999, 1000])
    )

    assert _passed(result) == []


def test_going_back_does_not_make_another_passage():
    trip = _trip([(0, 1000), (100, 2000), (200, 1500), (300, 2500)])

    result = expected.waits(_run(trip, stops=[1800, 2200]))

    # 1,800 m once, at 80 s. 2,200 m only in the last movement.
    assert _passed(result) == [80, 270]


@hypothesis.given(
    hypothesis.strategies.lists(
        hypothesis.strategies.integers(0, 20), min_size=2, max_size=12
    )
)
@hypothesis.settings(max_examples=50, deadline=None)
def test_passages_match_following_the_trip_by_hand(tens: list[int]):
    distances = [100 * ten for ten in tens]
    stops = [50, 300, 1000, 1999]
    by_hand = {}
    for sequence, stop in enumerate(stops, start=1):
        if distances[0] >= stop:
            continue
        for i, distance in enumerate(distances):
            if distance >= stop:
                before = distances[i - 1]
                share = (stop - before) / (distance - before)
                by_hand[sequence] = 60 * (i - 1 + share)
                break

    result = expected.waits(
        _run(_trip([(60 * i, d) for i, d in enumerate(distances)]), stops=stops)
    )

    passages = result.stop_passages
    assert not passages["stop_sequence"].duplicated().any()
    assert dict(
        zip(
            passages["stop_sequence"],
            (passages["passed_at"] - START) / pd.Timedelta(seconds=1),
            strict=True,
        )
    ) == pytest.approx(by_hand, abs=1e-5)


def test_a_repeated_passage_is_flagged_and_makes_no_headway():
    result = expected.waits(
        _run(_passing(0, "v1"), _passing(600, "v1"), _passing(900, "v2"))
    )

    assert _passed(result) == [0, 600, 900]
    assert result.stop_passages.sort_values("passed_at")[
        "is_repeated"
    ].tolist() == [False, True, False]
    assert result.headways["headway_secs"].tolist() == [900]


def test_a_passage_20_minutes_after_is_not_repeated():
    result = expected.waits(_run(_passing(0, "v1"), _passing(1200, "v1")))

    assert result.headways["headway_secs"].tolist() == [1200]


def test_repetition_is_counted_from_the_previous_passage_even_if_repeated():
    result = expected.waits(
        _run(_passing(0, "v1"), _passing(1000, "v1"), _passing(2000, "v1"))
    )

    assert result.stop_passages.sort_values("passed_at")[
        "is_repeated"
    ].tolist() == [False, True, True]


# Headways.


def test_headways_do_not_mix_route_directions():
    result = expected.waits(
        _run(
            _passing(0, "v1"),
            _passing(60, "v2", direction_id=1),
            _passing(120, "v3", route_id="split"),
        )
    )

    assert result.headways.empty
    assert result.route_wait_hourly.empty


def test_a_passage_in_minute_59_has_the_scheduled_headway_of_its_hour():
    result = expected.waits(
        _run(
            _passing(50 * MINUTE, "v1"),
            _passing(59 * MINUTE + 30, "v2"),
            scheduled={13: 900, 14: 300},
        )
    )

    assert result.headways["hour"].tolist() == [13]
    assert result.headways["scheduled_headway_secs"].tolist() == [900]
    assert result.headways["is_out_of_service"].tolist() == [False]


def test_a_headway_takes_the_hour_of_the_second_passage():
    result = expected.waits(
        _run(
            _passing(50 * MINUTE, "v1"),
            _passing(HOUR, "v2"),
            scheduled={13: 900, 14: 300},
        )
    )

    assert result.headways["hour"].tolist() == [14]
    assert result.headways["scheduled_headway_secs"].tolist() == [300]
    assert result.route_wait_hourly["hour"].tolist() == [14]


@pytest.mark.parametrize(
    "scheduled",
    [
        pytest.param({13: 600, 15: 600}, id="hour in the middle"),
        pytest.param({14: 600, 15: 600}, id="hour of the first passage"),
        pytest.param({13: 600, 14: 600}, id="hour of the second passage"),
    ],
)
def test_a_headway_over_an_hour_without_service_is_left_out(scheduled):
    result = expected.waits(
        _run(
            _passing(50 * MINUTE, "v1"),
            _passing(2 * HOUR + 10 * MINUTE, "v2"),
            scheduled=scheduled,
        )
    )

    assert result.headways["headway_secs"].tolist() == [80 * MINUTE]
    assert result.headways["is_out_of_service"].tolist() == [True]
    assert result.route_wait_hourly.empty


def test_a_headway_can_cross_midnight():
    result = expected.waits(
        _run(
            _passing(10 * HOUR + 50 * MINUTE, "v1"),
            _passing(11 * HOUR + 10 * MINUTE, "v2"),
            scheduled={23: 900, 0: 1800},
        )
    )

    assert result.headways["local_date"].tolist() == [NEXT_DAY]
    assert result.headways["hour"].tolist() == [0]
    assert result.headways["scheduled_headway_secs"].tolist() == [1800]
    assert result.headways["is_out_of_service"].tolist() == [False]
    assert result.route_wait_hourly["local_date"].tolist() == [NEXT_DAY]


def test_both_halves_of_a_split_route_take_the_round_trip_headway():
    result = expected.waits(
        _run(
            *(
                _passing(
                    seconds,
                    f"{route}{way}{seconds}",
                    route_id=route,
                    direction_id=way,
                )
                for route, way in (("split", 0), ("split", 1), ("A", 1))
                for seconds in (0, 600)
            ),
            scheduled={13: 900},
        )
    )

    headways = result.headways.set_index(["route_id", "direction_id"])
    scheduled = headways["scheduled_headway_secs"]
    assert scheduled["split", 0] == 900
    assert scheduled["split", 1] == 900
    # Not split: the headway of direction 0 is not the one of direction 1.
    assert pd.isna(scheduled["A", 1])


# Average wait.


def test_average_wait_weighs_the_long_headways():
    result = expected.waits(
        _run(
            _passing(0, "v1"),
            _passing(300, "v2"),
            _passing(1200, "v3"),
            scheduled={13: 600},
        )
    ).route_wait_hourly

    # Headways of 300 and 900 s: (300² + 900²) / (2 x 1200). Half of the mean
    # headway would be 300 s, which is the scheduled wait here.
    assert result.to_dict("records") == [
        {
            "route_id": "A",
            "direction_id": 0,
            "local_date": DAY,
            "hour": 13,
            "headway_count": 2,
            "headway_sum_secs": 1200,
            "headway_sq_sum": 900_000,
            "scheduled_product_sum": 720_000,
            "bunched_count": 0,
            "gap_count": 0,
            "average_wait_secs": pytest.approx(375),
            "scheduled_wait_secs": pytest.approx(300),
            "median_headway_secs": 600,
            "bunched_share": 0,
            "gap_share": 0,
        }
    ]


def test_headways_near_a_terminal_are_flagged_and_left_out_of_the_wait():
    # Route A has 10 km: the cut is 500 m, and both limits are inside.
    trips = [
        _trip([(start, 0), (start + 1000, 10_000)], vehicle_id=vehicle_id)
        for start, vehicle_id in ((0, "v1"), (300, "v2"), (900, "v3"))
    ]
    stops = (499, 500, 9500, 9501)

    result = expected.waits(_run(*trips, stops=stops, scheduled=ALL_DAY))

    flags = result.headways.groupby("stop_sequence")["is_near_terminal"]
    assert flags.agg(["all", "any"]).to_numpy().tolist() == [
        [True, True],
        [False, False],
        [False, False],
        [True, True],
    ]
    assert result.route_wait_hourly["headway_count"].sum() == 4


def test_the_terminal_cut_of_a_short_route_is_a_share_of_it():
    # 10% of 2 km is 200 m.
    trips = [
        _trip(
            [(start, 0), (start + 200, 2000)],
            vehicle_id=vehicle_id,
            route_id="short",
        )
        for start, vehicle_id in ((0, "v1"), (300, "v2"))
    ]

    result = expected.waits(
        _run(*trips, stops=(199, 200, 1800, 1801), scheduled=ALL_DAY)
    )

    assert result.headways["is_near_terminal"].tolist() == [
        True,
        False,
        False,
        True,
    ]


def test_wait_keeps_the_same_hour_of_two_days_apart():
    day = 24 * HOUR
    result = expected.waits(
        _run(
            *(
                _passing(seconds, f"v{seconds}")
                for seconds in (0, 600, day, day + 300)
            ),
            scheduled=dict.fromkeys(range(24), 900),
        )
    )

    # The headway from one day to the other is of the second one.
    rows = result.route_wait_hourly
    assert rows["local_date"].tolist() == [DAY, NEXT_DAY]
    assert rows["hour"].tolist() == [13, 13]
    assert rows["headway_sum_secs"].tolist() == [600, day - 600 + 300]
    # The schedule has no date: both days take the one of 13:00.
    assert result.headways["scheduled_headway_secs"].tolist() == [900] * 3


def test_bunched_is_under_25_percent_and_gap_is_over_double():
    # Scheduled: 400 s. Headways: 99, 100, 800 and 801 s.
    result = expected.waits(
        _run(
            *(
                _passing(seconds, f"v{seconds}")
                for seconds in (0, 99, 199, 999, 1800)
            ),
            scheduled={13: 400},
        )
    ).route_wait_hourly

    assert result["headway_count"].tolist() == [4]
    assert result["bunched_count"].tolist() == [1]
    assert result["gap_count"].tolist() == [1]
    assert result["bunched_share"].tolist() == [0.25]
    assert result["gap_share"].tolist() == [0.25]
    assert result["median_headway_secs"].tolist() == [450]


def test_waits_are_joined_by_adding_not_by_averaging():
    result = expected.waits(
        _run(
            *(_passing(seconds, f"a{seconds}") for seconds in (0, 300)),
            *(
                _passing(seconds, f"b{seconds}", route_id="split")
                for seconds in (0, 900)
            ),
        )
    ).route_wait_hourly

    assert len(result) == 2
    assert expected.average_wait_secs(result) == pytest.approx(375)
    assert expected.scheduled_wait_secs(result) == pytest.approx(300)


# The 2-hour sample. The numbers are in docs/planos/plano-gold.md.


@pytest.fixture(scope="module")
def sample() -> expected.Run:
    return expected.read_run(SAMPLE, REFERENCE)


@pytest.fixture(scope="module")
def sample_waits(sample: expected.Run) -> expected.Waits:
    return expected.waits(sample)


@needs_sample
def test_sample_speed(sample: expected.Run):
    result = expected.speeds(sample)

    routes = result.route_speed_hourly
    # 13.39 before the long stands were left out, on 2026-12-23.
    assert expected.speed_kmh(routes) == pytest.approx(13.78, abs=0.005)
    assert routes["too_fast_count"].sum() == 1214
    # What enters or leaves a corridor is only in the routes.
    assert (
        0
        < result.corridor_speed_hourly["movement_count"].sum()
        < routes["movement_count"].sum()
    )


@needs_sample
def test_sample_passages(sample_waits: expected.Waits):
    passages = sample_waits.stop_passages

    assert len(passages) == 498_244
    assert passages["is_repeated"].sum() == 3381
    assert not passages.duplicated(["trip_id", "stop_sequence"]).any()


@needs_sample
def test_sample_wait(sample_waits: expected.Waits):
    # The exploration kept every headway whose own hour has a scheduled one.
    # The spec also leaves out the ones over an earlier hour without service.
    # Numbers of the silver with the direction correction (ADR 0018); the
    # exploration, before it, had 408,779 headways, 13.1251 and 9.2014 min.
    headways = sample_waits.headways
    explored = headways[headways["scheduled_headway_secs"].notna()]
    secs = explored["headway_secs"]
    weighted = secs * explored["scheduled_headway_secs"]
    assert len(explored) == 415_109
    assert (secs**2).sum() / secs.sum() / 120 == pytest.approx(
        13.0010, abs=5e-5
    )
    assert weighted.sum() / secs.sum() / 120 == pytest.approx(9.2187, abs=5e-5)
    assert explored["is_out_of_service"].sum() == 22

    rows = sample_waits.route_wait_hourly
    # And, since 2026-12-22, the ones near a terminal (ADR 0014).
    in_service = explored[~explored["is_out_of_service"]]
    assert in_service["is_near_terminal"].sum() == 22_103
    assert rows["headway_count"].sum() == 415_109 - 22 - 22_103
    assert expected.average_wait_secs(rows) / 60 == pytest.approx(
        12.93, abs=0.005
    )
    assert expected.scheduled_wait_secs(rows) / 60 == pytest.approx(
        9.24, abs=0.005
    )


@needs_sample
def test_a_few_routes_give_the_same_rows_as_the_whole_sample(
    sample: expected.Run, sample_waits: expected.Waits
):
    routes = ["1012-10", "6450-10"]  # The first one is split.
    few = expected.read_run(SAMPLE, REFERENCE, routes=routes)

    for rows, all_rows in (
        (
            expected.speeds(few).route_speed_hourly,
            expected.speeds(sample).route_speed_hourly,
        ),
        (
            expected.waits(few).route_wait_hourly,
            sample_waits.route_wait_hourly,
        ),
    ):
        assert set(rows["route_id"]) == set(routes)
        pd.testing.assert_frame_equal(
            rows,
            all_rows[all_rows["route_id"].isin(routes)].reset_index(drop=True),
        )


@needs_sample
def test_a_route_out_of_the_silver_is_refused():
    with pytest.raises(ValueError, match="nope-10"):
        expected.read_run(SAMPLE, REFERENCE, routes=["6450-10", "nope-10"])
