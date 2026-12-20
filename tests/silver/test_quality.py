"""Tests for the quality report: rates, limits and what it counts."""

import json

import pandas as pd
import pytest

from peabiru.silver import quality
from peabiru.silver import settings


def _readings(**columns):
    defaults = {
        "route_id": "1012-10",
        "trip_id": "run:a",
        "corridor_id": 7,
        "distance_outside_city_m": 0.0,
        "vehicle_id": "v1",
        "direction_id": 0,
        "reported_direction_id": 0,
    }
    return pd.DataFrame({**defaults, **columns}, index=range(4))


def _report(counts, **tables):
    defaults = {
        "split_points": pd.DataFrame({"route_id": [], "excluded_reason": []}),
        "trips": pd.DataFrame(
            {
                "start_reason": [],
                "is_complete": [],
                "is_direction_corrected": [],
            }
        ),
        "jumps": pd.DataFrame({"action": []}),
    }
    return quality.build_report(
        "run",
        "2026-12-18",
        counts,
        quality.Tables(**defaults | tables),
        {"matched": 3, "route_excluded": 1},
    )


def test_the_reasons_are_the_ones_with_a_limit():
    assert tuple(settings.QUARANTINE_MAX_RATE) == quality.REASONS


def test_rates_are_over_all_the_readings():
    counts = quality.ReadingCounts()
    counts.add(_readings(), {quality.OFF_ROUTE: 1}, {})
    counts.add(_readings().iloc[:0], {quality.OFF_ROUTE: 3}, {})

    report = _report(counts)

    assert report["readings"]["total"] == 8
    assert report["readings"]["valid"] == 4
    assert report["readings"]["quarantined"] == 4
    assert report["quarantine"]["off_route"] == {
        "count": 4,
        "rate": 0.5,
        "max_rate": 0.001,
        "passed": False,
    }
    assert list(report["quarantine"]) == list(quality.REASONS)
    assert report["quarantine"]["impossible_jump"]["count"] == 0


@pytest.mark.parametrize(("quarantined", "passed"), [(5, True), (6, False)])
def test_only_a_rate_above_the_limit_fails(quarantined, passed):
    counts = quality.ReadingCounts(
        valid=1000 - quarantined,
        quarantined={quality.IMPOSSIBLE_JUMP: quarantined},
    )

    report = _report(counts)

    assert report["passed"] is passed
    failures = quality.failures(report)
    assert len(failures) == (0 if passed else 1)
    if not passed:
        assert "impossible_jump" in failures[0]
        assert "0.600%" in failures[0]
        assert "0.500%" in failures[0]


def test_counts_of_the_valid_readings():
    counts = quality.ReadingCounts()
    counts.add(
        _readings(
            route_id=["a", "b", "b", "c"],
            trip_id=["run:1", None, None, None],
            corridor_id=pd.array([1, None, None, None], dtype="Int64"),
            distance_outside_city_m=[0.0, 0.5, 900.0, 0.0],
        ),
        {},
        {"b": "poor_fit", "c": "too_few_readings"},
    )
    split_points = pd.DataFrame(
        {
            "route_id": ["b", "c", "d", "e"],
            "excluded_reason": ["poor_fit", "too_few_readings", None, None],
        }
    )

    report = _report(counts, split_points=split_points)

    assert report["readings"]["outside_city"] == 2
    assert report["readings"]["in_corridor"] == 1
    assert report["readings"]["without_trip"] == 3
    split = report["split"]
    assert split["routes_cut"] == 2
    assert split["routes_excluded"] == 2
    assert split["excluded"]["poor_fit"] == {"routes": 1, "readings": 2}
    assert split["excluded"]["too_few_readings"] == {"routes": 1, "readings": 1}
    assert split["excluded"]["no_shape"] == {"routes": 0, "readings": 0}


def test_counts_of_the_corrected_directions():
    counts = quality.ReadingCounts()
    for vehicle in ("v1", "v2"):
        # Two readings corrected in each part, one of them then quarantined.
        corrected = _readings(
            vehicle_id=[vehicle, vehicle, f"{vehicle}b", f"{vehicle}b"],
            direction_id=[1, 1, 1, 0],
            reported_direction_id=[0, 0, 1, 0],
        )
        counts.add_corrections(corrected, stretches=1)
        counts.add(corrected.iloc[1:], {quality.OFF_ROUTE: 1}, {})

    report = _report(counts)

    assert report["direction_corrections"] == {
        "readings": 4,
        "valid": 2,
        "quarantined": 2,
        "vehicles": 2,
        "stretches": 2,
        "trips": 0,
    }


def test_counts_of_trips_jumps_and_predictions():
    report = _report(
        quality.ReadingCounts(valid=1),
        trips=pd.DataFrame(
            {
                "start_reason": ["gap", "gap", "jump"],
                "is_complete": [True, False, False],
                "is_direction_corrected": [False, True, False],
            }
        ),
        jumps=pd.DataFrame({"action": ["quarantine", "new_trip", "new_trip"]}),
    )

    assert report["trips"]["total"] == 3
    assert report["trips"]["complete"] == 1
    assert report["trips"]["by_start_reason"]["gap"] == 2
    assert report["trips"]["by_start_reason"]["backward"] == 0
    assert report["direction_corrections"]["trips"] == 1
    assert report["jumps"]["total"] == 3
    assert report["jumps"]["by_action"] == {
        "quarantine": 1,
        "new_trip": 2,
        "no_trip": 0,
    }
    assert report["predictions"] == {
        "total": 4,
        "by_stop_match": {"matched": 3, "route_excluded": 1},
    }


def test_the_limits_are_the_ones_in_the_settings(monkeypatch):
    monkeypatch.setattr(settings, "OFF_ROUTE_M", 77)

    limits = _report(quality.ReadingCounts(valid=1))["limits"]

    assert limits["OFF_ROUTE_M"] == 77
    assert limits["TRIP_END_TOLERANCE_M"] == 500
    assert limits["QUARANTINE_MAX_RATE"] == dict(settings.QUARANTINE_MAX_RATE)
    # How the work is divided is not a limit and changes no result.
    assert not [name for name in limits if name.startswith("STAGE_")]


def test_the_report_is_json():
    report = _report(quality.ReadingCounts(valid=1))
    assert json.loads(json.dumps(report)) == report
