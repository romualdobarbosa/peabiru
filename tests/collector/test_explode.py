"""Tests for turning a /Posicao snapshot into readings."""

import copy
import datetime as dt
from typing import Any

import pytest

from collector import fake_api
from peabiru.collector import explode
from peabiru.collector import models

UTC = dt.UTC
RECEIVED_AT = dt.datetime(2026, 12, 17, 17, 3, 40, tzinfo=UTC)
RUN_ID = "2026-12-17"


def _vehicle(**overrides: Any) -> dict[str, Any]:
    vehicle = {
        "p": 11433,
        "a": True,
        "ta": "2026-12-17T17:03:22Z",
        "py": -23.5505,
        "px": -46.6333,
    }
    vehicle.update(overrides)
    return vehicle


def _line(vehicles: list[Any], **overrides: Any) -> dict[str, Any]:
    line = {
        "c": "8000-10",
        "cl": 33887,
        "sl": 1,
        "lt0": "TERM. LAPA",
        "lt1": "PRACA RAMOS DE AZEVEDO",
        "qv": len(vehicles),
        "vs": vehicles,
    }
    line.update(overrides)
    return line


def _snapshot(lines: list[Any], hr: Any = "14:03") -> dict[str, Any]:
    return {"hr": hr, "l": lines}


def _explode(body: dict[str, Any]) -> explode.ExplodeResult:
    return explode.explode(
        body, collection_run_id=RUN_ID, received_at=RECEIVED_AT
    )


def test_one_reading_per_vehicle_with_all_fields():
    body = _snapshot(
        [
            _line([_vehicle(), _vehicle(p=11434, a=False, py=-23.5, px=-46.6)]),
            _line([_vehicle(p=22001)], c="875A-10", cl=1273, sl=2),
        ]
    )

    result = _explode(body)

    assert result.failures == []
    assert [r.vehicle_id for r in result.readings] == [
        "11433",
        "11434",
        "22001",
    ]
    first = result.readings[0]
    assert first.route == "8000-10"
    assert first.route_code == 33887
    assert first.direction == 1
    assert first.accessible is True
    assert first.captured_at == dt.datetime(2026, 12, 17, 17, 3, 22, tzinfo=UTC)
    assert first.location.model_dump() == {
        "type": "Point",
        "coordinates": (-46.6333, -23.5505),
    }
    third = result.readings[2]
    assert third.route == "875A-10"
    assert third.direction == 2


def test_lineage_metadata():
    result = _explode(_snapshot([_line([_vehicle()])]))

    lineage = result.readings[0].lineage
    assert lineage.collection_run_id == RUN_ID
    assert lineage.snapshot_hr == "14:03"
    assert lineage.snapshot_id == explode.snapshot_id(RUN_ID, RECEIVED_AT)
    assert lineage.received_at == RECEIVED_AT
    assert lineage.schema_version == models.SCHEMA_VERSION


def test_captured_at_is_converted_to_utc():
    vehicle = _vehicle(ta="2026-12-17T14:03:22-03:00")

    result = _explode(_snapshot([_line([vehicle])]))

    captured_at = result.readings[0].captured_at
    assert captured_at.utcoffset() == dt.timedelta(0)
    assert captured_at == dt.datetime(2026, 12, 17, 17, 3, 22, tzinfo=UTC)


def test_reading_serializes_to_a_geojson_document():
    result = _explode(_snapshot([_line([_vehicle()])]))

    document = result.readings[0].model_dump(mode="json")

    assert document["location"] == {
        "type": "Point",
        "coordinates": [-46.6333, -23.5505],
    }
    assert document["captured_at"] == "2026-12-17T17:03:22Z"


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"ta": "not a date"}, "ta"),
        ({"ta": "2026-12-17T17:03:22"}, "ta"),  # no timezone
        ({"py": "north"}, "py"),
        ({"py": -95.0}, "py"),
        ({"px": 200.0}, "px"),
        ({"p": None}, "p"),
        ({"a": "maybe"}, "a"),
    ],
)
def test_invalid_vehicle_becomes_failure_and_spares_the_others(
    overrides, field
):
    bad = _vehicle(**{"p": 99999, **overrides})
    body = _snapshot([_line([_vehicle(), bad, _vehicle(p=11435)])])

    result = _explode(body)

    assert [r.vehicle_id for r in result.readings] == ["11433", "11435"]
    assert len(result.failures) == 1
    failure = result.failures[0]
    assert failure.scope == "vehicle"
    assert failure.reason.startswith(f"vehicle.{field}:")
    assert failure.detail
    assert failure.line_index == 0
    assert failure.vehicle_index == 1
    assert failure.raw == bad


def test_missing_vehicle_field_is_a_failure():
    bad = _vehicle()
    del bad["ta"]

    result = _explode(_snapshot([_line([bad])]))

    assert result.readings == []
    assert result.failures[0].reason == "vehicle.ta:missing"


def test_vehicle_that_is_not_an_object_is_a_failure():
    result = _explode(_snapshot([_line(["junk", _vehicle()])]))

    assert len(result.readings) == 1
    assert result.failures[0].scope == "vehicle"
    assert result.failures[0].vehicle_index == 0


def test_invalid_line_fails_each_of_its_vehicles_only():
    bad_line = _line([_vehicle(p=1), _vehicle(p=2)], sl=3)
    body = _snapshot([bad_line, _line([_vehicle()])])

    result = _explode(body)

    assert [r.vehicle_id for r in result.readings] == ["11433"]
    assert len(result.failures) == 2
    assert {f.reason for f in result.failures} == {"line.sl:literal_error"}
    assert [f.vehicle_index for f in result.failures] == [0, 1]
    assert all(f.scope == "line" for f in result.failures)


def test_line_without_vehicle_list_is_one_failure():
    bad_line = _line([])
    bad_line["vs"] = None

    result = _explode(_snapshot([bad_line]))

    assert result.readings == []
    assert len(result.failures) == 1
    assert result.failures[0].reason.startswith("line.vs:")
    assert result.failures[0].vehicle_index is None


def test_invalid_snapshot_is_one_failure_and_no_readings():
    result = _explode({"l": []})

    assert result.readings == []
    assert len(result.failures) == 1
    assert result.failures[0].scope == "snapshot"
    assert result.failures[0].reason == "snapshot.hr:missing"


@pytest.mark.parametrize("hr", ["25:00", "1403", "14:3", 1403])
def test_malformed_hr_is_a_snapshot_failure(hr):
    result = _explode(_snapshot([_line([_vehicle()])], hr=hr))

    assert result.readings == []
    assert result.failures[0].reason.startswith("snapshot.hr:")


def test_extra_fields_are_allowed_in_the_raw_models():
    vehicle = _vehicle(new_field="x")
    line = _line([vehicle], other=1)
    body = _snapshot([line])
    body["extra"] = True

    result = _explode(body)

    assert result.failures == []
    assert len(result.readings) == 1


def test_explode_does_not_mutate_the_body():
    body = _snapshot([_line([_vehicle(), _vehicle(ta="bad")])])
    before = copy.deepcopy(body)

    _explode(body)

    assert body == before


def test_explode_is_deterministic():
    body = _snapshot([_line([_vehicle(), _vehicle(p=2)])])

    assert _explode(body) == _explode(body)


def test_naive_received_at_is_rejected():
    with pytest.raises(ValueError, match="received_at"):
        explode.explode(
            _snapshot([]),
            collection_run_id=RUN_ID,
            received_at=dt.datetime(2026, 12, 17, 17, 3, 40),
        )


def test_empty_snapshot_has_no_readings_and_no_failures():
    result = _explode(_snapshot([]))

    assert result == explode.ExplodeResult(readings=[], failures=[])


# The real answer


def test_real_snapshot_validates_whole():
    body = fake_api.fixture_body()
    raw = [(line, v) for line in body["l"] for v in line["vs"]]

    result = explode.explode(
        body,
        collection_run_id=RUN_ID,
        received_at=fake_api.FIXTURE_RECEIVED_AT,
    )

    assert result.failures == []
    assert [
        (r.vehicle_id, r.route, r.route_code, r.direction, r.accessible)
        for r in result.readings
    ] == [
        (str(v["p"]), line["c"], line["cl"], line["sl"], v["a"])
        for line, v in raw
    ]
    assert [r.location.coordinates for r in result.readings] == [
        (v["px"], v["py"]) for _, v in raw
    ]


def test_real_times_are_utc_in_ta_and_local_in_hr():
    body = fake_api.fixture_body()
    received_at = fake_api.FIXTURE_RECEIVED_AT

    result = explode.explode(
        body, collection_run_id=RUN_ID, received_at=received_at
    )

    assert body["hr"] == "11:40"
    assert result.readings[0].lineage.snapshot_id == (
        f"{RUN_ID}:2026-12-18T14:40:45.638Z"
    )
    assert result.readings[0].captured_at == dt.datetime(
        2026, 12, 18, 14, 40, 31, tzinfo=UTC
    )
    lags = [received_at - r.captured_at for r in result.readings]
    assert min(lags) >= dt.timedelta(0)
    # One vehicle had sent nothing for 32 minutes and is still listed.
    assert max(lags) > dt.timedelta(minutes=30)


# content hash


def test_content_hash_ignores_hr_and_key_order():
    line = _line([_vehicle()])
    reordered = dict(reversed(line.items()))

    assert explode.content_hash(
        _snapshot([line], hr="14:03")
    ) == explode.content_hash(_snapshot([reordered], hr="14:04"))


@pytest.mark.parametrize(
    "lines",
    [
        [],
        [_line([_vehicle(ta="2026-12-17T17:03:23Z")])],
        [_line([_vehicle(px=-46.6334)])],
        [_line([_vehicle()], cl=1)],
        [_line([_vehicle(), _vehicle(p=2)])],
    ],
)
def test_content_hash_changes_with_lines_and_vehicles(lines):
    original = explode.content_hash(_snapshot([_line([_vehicle()])]))

    assert explode.content_hash(_snapshot(lines)) != original


def test_content_hash_of_a_malformed_body():
    bodies: list[dict[str, Any]] = [
        {},
        {"hr": "14:03", "l": None},
        {"hr": "14:03", "l": "broken"},
        {"hr": "14:03", "Message": "one error"},
        {"hr": "14:03", "Message": "another error"},
    ]

    hashes = [explode.content_hash(body) for body in bodies]

    # Without a list in ``l`` the rest of the body tells them apart.
    assert len(set(hashes)) == len(bodies)
    assert explode.content_hash({"hr": "14:04", "l": None}) == hashes[1]


# hr resolution and snapshot id


@pytest.mark.parametrize(
    ("hr", "received_at", "expected"),
    [
        # 17:03:40 UTC is 14:03:40 in São Paulo (UTC-3).
        ("14:03", RECEIVED_AT, "2026-12-17T14:03:00-03:00"),
        # Received just after midnight, hr still from the day before.
        (
            "23:59",
            dt.datetime(2026, 12, 18, 3, 0, 20, tzinfo=UTC),
            "2026-12-17T23:59:00-03:00",
        ),
        # Received just before midnight, SPTrans clock slightly ahead.
        (
            "00:00",
            dt.datetime(2026, 12, 18, 2, 59, 50, tzinfo=UTC),
            "2026-12-18T00:00:00-03:00",
        ),
    ],
)
def test_resolve_hr(hr, received_at, expected):
    resolved = explode.resolve_hr(hr, received_at)

    assert resolved.isoformat() == expected


def test_snapshot_id_is_the_reception_time_in_utc_milliseconds():
    received = dt.datetime(2026, 12, 17, 17, 3, 40, 123999, tzinfo=UTC)

    expected = "2026-12-17:2026-12-17T17:03:40.123Z"
    assert explode.snapshot_id(RUN_ID, received) == expected
    # What Mongo gives back: cut to milliseconds. And any other time zone.
    stored = received.replace(microsecond=123000)
    assert explode.snapshot_id(RUN_ID, stored) == expected
    local = received.astimezone(explode.SAO_PAULO)
    assert explode.snapshot_id(RUN_ID, local) == expected


def test_snapshot_id_tells_apart_two_responses_of_one_minute():
    later = RECEIVED_AT + dt.timedelta(seconds=5)

    assert explode.snapshot_id(RUN_ID, RECEIVED_AT) != explode.snapshot_id(
        RUN_ID, later
    )


def test_snapshot_id_rejects_naive_received_at():
    with pytest.raises(ValueError, match="aware"):
        explode.snapshot_id(RUN_ID, dt.datetime(2026, 12, 17, 17, 3))


def test_explode_keeps_the_raw_id_it_is_given():
    # Raw stored before 2026-12-18 has ids of another format.
    result = explode.explode(
        _snapshot([_line([_vehicle()])]),
        collection_run_id=RUN_ID,
        received_at=RECEIVED_AT,
        raw_id="2026-12-17:2026-12-17T14:03",
    )

    (reading,) = result.readings
    assert reading.lineage.snapshot_id == "2026-12-17:2026-12-17T14:03"
