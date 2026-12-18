"""Tests for writing raw snapshots and bronze readings to Mongo."""

import datetime as dt
from typing import Any

import pymongo
import pymongo.database
import pytest

from collector import fake_api
from peabiru.collector import explode
from peabiru.collector import models
from peabiru.collector import store

UTC = dt.UTC
RUN_ID = "2026-12-17"
RECEIVED_AT = dt.datetime(2026, 12, 17, 17, 32, 10, tzinfo=UTC)


def _body() -> dict[str, Any]:
    return fake_api.fixture_body()


def _readings(
    body: dict[str, Any], received_at: dt.datetime = RECEIVED_AT
) -> list[models.Reading]:
    return explode.explode(
        body, collection_run_id=RUN_ID, received_at=received_at
    ).readings


def _reading(**overrides: Any) -> models.Reading:
    fields: dict[str, Any] = {
        "vehicle_id": "11433",
        "route": "8000-10",
        "route_code": 33435,
        "direction": 1,
        "accessible": True,
        "captured_at": dt.datetime(2026, 12, 17, 17, 31, 48, tzinfo=UTC),
        "location": models.Point(coordinates=(-46.70412, -23.52187)),
        "lineage": models.Lineage(
            collection_run_id=RUN_ID,
            snapshot_id=f"{RUN_ID}:2026-12-17T14:32",
            snapshot_hr="14:32",
            received_at=RECEIVED_AT,
        ),
    }
    fields.update(overrides)
    return models.Reading(**fields)


def _dump(db: pymongo.database.Database, name: str) -> list[dict[str, Any]]:
    return list(db[name].find().sort("_id", 1))


# Unit tests: document shapes, no Mongo needed.


def test_raw_document_keeps_body_and_uses_snapshot_id():
    body = _body()
    received_at = fake_api.FIXTURE_RECEIVED_AT
    doc = store.raw_snapshot_document(
        body, collection_run_id=RUN_ID, received_at=received_at
    )
    assert doc["_id"] == explode.snapshot_id(RUN_ID, received_at)
    assert doc["content_hash"] == explode.content_hash(body)
    assert doc["collection_run_id"] == RUN_ID
    assert doc["hr"] == "11:40"
    assert doc["hr_at"] == dt.datetime(2026, 12, 18, 14, 40, tzinfo=UTC)
    assert doc["received_at"] == received_at
    assert doc["body"] == body
    assert doc["body"] is not body


def test_raw_document_hr_after_midnight_gets_previous_day():
    received = dt.datetime(2026, 12, 18, 3, 0, 20, tzinfo=UTC)  # 00:00:20
    doc = store.raw_snapshot_document(
        {"hr": "23:59", "l": []}, collection_run_id=RUN_ID, received_at=received
    )
    assert doc["_id"] == f"{RUN_ID}:2026-12-18T03:00:20.000Z"
    assert doc["hr_at"] == dt.datetime(2026, 12, 18, 2, 59, tzinfo=UTC)


@pytest.mark.parametrize("bad_hr", [None, "25:00", 1432, "14h32"])
def test_raw_document_with_bad_hr_still_has_an_id(bad_hr):
    doc = store.raw_snapshot_document(
        {"hr": bad_hr, "l": []},
        collection_run_id=RUN_ID,
        received_at=RECEIVED_AT,
    )
    assert doc["_id"] == f"{RUN_ID}:2026-12-17T17:32:10.000Z"
    assert doc["hr"] == bad_hr
    assert doc["hr_at"] is None


def test_raw_document_without_lines_still_has_an_id_and_a_hash():
    body = {"hr": "14:32"}
    doc = store.raw_snapshot_document(
        body, collection_run_id=RUN_ID, received_at=RECEIVED_AT
    )
    assert doc["_id"] == explode.snapshot_id(RUN_ID, RECEIVED_AT)
    assert doc["content_hash"] == explode.content_hash(body)
    assert doc["body"] == body


def test_raw_document_rejects_naive_received_at():
    with pytest.raises(ValueError, match="aware"):
        store.raw_snapshot_document(
            _body(),
            collection_run_id=RUN_ID,
            received_at=dt.datetime(2026, 12, 17, 17, 32),
        )


def test_reading_document_has_natural_key_id_and_geojson():
    doc = store.reading_document(_reading())
    assert doc["_id"] == "11433@2026-12-17T17:31:48.000Z"
    assert doc["vehicle_id"] == "11433"
    assert doc["captured_at"] == dt.datetime(
        2026, 12, 17, 17, 31, 48, tzinfo=UTC
    )
    assert doc["location"] == {
        "type": "Point",
        "coordinates": [-46.70412, -23.52187],
    }
    assert doc["lineage"]["snapshot_id"] == f"{RUN_ID}:2026-12-17T14:32"
    assert doc["lineage"]["schema_version"] == models.SCHEMA_VERSION


def test_reading_document_truncates_captured_at_to_milliseconds():
    # Mongo keeps milliseconds only; the key must match what is stored.
    captured = dt.datetime(2026, 12, 17, 17, 31, 48, 123456, tzinfo=UTC)
    doc = store.reading_document(_reading(captured_at=captured))
    assert doc["captured_at"] == captured.replace(microsecond=123000)
    assert doc["_id"] == "11433@2026-12-17T17:31:48.123Z"


def test_upsert_of_nothing_does_not_touch_mongo():
    result = store.upsert_readings(None, [])  # type: ignore[arg-type]
    assert result == store.UpsertResult(inserted=0, unchanged=0, conflicts=[])


# Integration tests: real Mongo from compose.yaml.


@pytest.mark.integration
def test_ensure_indexes_creates_unique_and_geo_indexes(mongo_db):
    store.ensure_indexes(mongo_db)
    store.ensure_indexes(mongo_db)  # running again is harmless

    readings = mongo_db[store.READINGS].index_information()
    assert readings["vehicle_id_1_captured_at_1"]["key"] == [
        ("vehicle_id", 1),
        ("captured_at", 1),
    ]
    assert readings["vehicle_id_1_captured_at_1"]["unique"] is True
    assert readings["location_2dsphere"]["key"] == [("location", "2dsphere")]
    assert readings["lineage.snapshot_id_1"]["key"] == [
        ("lineage.snapshot_id", 1)
    ]


def _create_old_raw_index(db: pymongo.database.Database) -> None:
    """The unique index the collector created until 2026-12-18."""
    db[store.RAW_SNAPSHOTS].create_index(
        [("collection_run_id", 1), ("hr_at", 1)],
        unique=True,
        partialFilterExpression={"hr_at": {"$type": "date"}},
    )


@pytest.mark.integration
def test_ensure_indexes_drops_the_old_unique_hr_index(mongo_db):
    _create_old_raw_index(mongo_db)
    body = _body()
    store.insert_raw_snapshot(
        mongo_db, body, collection_run_id=RUN_ID, received_at=RECEIVED_AT
    )

    store.ensure_indexes(mongo_db)
    store.ensure_indexes(mongo_db)

    assert list(mongo_db[store.RAW_SNAPSHOTS].index_information()) == ["_id_"]
    assert store.insert_raw_snapshot(
        mongo_db,
        body | {"l": []},
        collection_run_id=RUN_ID,
        received_at=RECEIVED_AT + dt.timedelta(seconds=5),
    )
    assert mongo_db[store.RAW_SNAPSHOTS].count_documents({}) == 2


@pytest.mark.integration
def test_insert_raw_twice_keeps_one_untouched_copy(mongo_db):
    store.ensure_indexes(mongo_db)
    body = _body()
    first = store.insert_raw_snapshot(
        mongo_db, body, collection_run_id=RUN_ID, received_at=RECEIVED_AT
    )
    stored = _dump(mongo_db, store.RAW_SNAPSHOTS)

    body["l"] = []
    second = store.insert_raw_snapshot(
        mongo_db, body, collection_run_id=RUN_ID, received_at=RECEIVED_AT
    )

    assert first is True
    assert second is False
    assert _dump(mongo_db, store.RAW_SNAPSHOTS) == stored
    assert stored[0]["body"] == _body()


@pytest.mark.integration
def test_same_hr_on_two_days_of_one_run_are_two_snapshots(mongo_db):
    store.ensure_indexes(mongo_db)
    body = _body()
    day_two = RECEIVED_AT + dt.timedelta(days=1)
    assert store.insert_raw_snapshot(
        mongo_db, body, collection_run_id=RUN_ID, received_at=RECEIVED_AT
    )
    assert store.insert_raw_snapshot(
        mongo_db, body, collection_run_id=RUN_ID, received_at=day_two
    )
    assert store.insert_raw_snapshot(
        mongo_db, body, collection_run_id="other-run", received_at=RECEIVED_AT
    )
    assert mongo_db[store.RAW_SNAPSHOTS].count_documents({}) == 3


@pytest.mark.integration
def test_raw_with_bad_hr_is_stored_anyway(mongo_db):
    store.ensure_indexes(mongo_db)
    for seconds in (0, 15):
        assert store.insert_raw_snapshot(
            mongo_db,
            {"hr": None, "l": "broken"},
            collection_run_id=RUN_ID,
            received_at=RECEIVED_AT + dt.timedelta(seconds=seconds),
        )
    assert mongo_db[store.RAW_SNAPSHOTS].count_documents({"hr_at": None}) == 2


@pytest.mark.integration
def test_writing_the_same_snapshot_twice_changes_nothing(mongo_db):
    store.ensure_indexes(mongo_db)
    body = _body()
    readings = _readings(body)

    store.insert_raw_snapshot(
        mongo_db, body, collection_run_id=RUN_ID, received_at=RECEIVED_AT
    )
    first = store.upsert_readings(mongo_db, readings)
    raw_after_first = _dump(mongo_db, store.RAW_SNAPSHOTS)
    readings_after_first = _dump(mongo_db, store.READINGS)

    store.insert_raw_snapshot(
        mongo_db, body, collection_run_id=RUN_ID, received_at=RECEIVED_AT
    )
    second = store.upsert_readings(mongo_db, readings)

    assert first == store.UpsertResult(
        inserted=len(readings), unchanged=0, conflicts=[]
    )
    assert second == store.UpsertResult(
        inserted=0, unchanged=len(readings), conflicts=[]
    )
    assert _dump(mongo_db, store.RAW_SNAPSHOTS) == raw_after_first
    assert _dump(mongo_db, store.READINGS) == readings_after_first
    assert len(readings_after_first) == len(readings)


@pytest.mark.integration
def test_repeated_reading_from_a_later_snapshot_keeps_first_lineage(mongo_db):
    store.ensure_indexes(mongo_db)
    store.upsert_readings(mongo_db, [_reading()])
    later = _reading(
        lineage=models.Lineage(
            collection_run_id=RUN_ID,
            snapshot_id=f"{RUN_ID}:2026-12-17T14:33",
            snapshot_hr="14:33",
            received_at=RECEIVED_AT + dt.timedelta(minutes=1),
        )
    )

    result = store.upsert_readings(mongo_db, [later])

    assert result == store.UpsertResult(inserted=0, unchanged=1, conflicts=[])
    (doc,) = _dump(mongo_db, store.READINGS)
    assert doc["lineage"]["snapshot_hr"] == "14:32"


@pytest.mark.integration
@pytest.mark.parametrize(
    "change",
    [
        {"route": "875A-10"},
        {"route_code": 1},
        {"direction": 2},
        {"accessible": False},
        {"location": models.Point(coordinates=(-46.6, -23.5))},
    ],
)
def test_same_key_different_content_keeps_first_and_reports(mongo_db, change):
    store.ensure_indexes(mongo_db)
    original = _reading()
    store.upsert_readings(mongo_db, [original])
    kept = _dump(mongo_db, store.READINGS)
    other = _reading(**change)

    result = store.upsert_readings(mongo_db, [other, _reading(vehicle_id="9")])

    assert result.inserted == 1
    assert result.unchanged == 0
    assert result.conflicts == [other]
    assert mongo_db[store.READINGS].find_one({"_id": kept[0]["_id"]}) == kept[0]


@pytest.mark.integration
def test_conflict_inside_one_batch_keeps_the_first_in_order(mongo_db):
    store.ensure_indexes(mongo_db)
    first = _reading(route="8000-10")
    duplicate = _reading(route="8000-10")
    conflicting = _reading(route="875A-10")

    result = store.upsert_readings(mongo_db, [first, conflicting, duplicate])

    assert result == store.UpsertResult(
        inserted=1, unchanged=1, conflicts=[conflicting]
    )
    (doc,) = _dump(mongo_db, store.READINGS)
    assert doc["route"] == "8000-10"


@pytest.mark.integration
def test_readings_answer_geo_queries(mongo_db):
    store.ensure_indexes(mongo_db)
    store.upsert_readings(mongo_db, _readings(_body()))
    near = mongo_db[store.READINGS].find(
        {
            "location": {
                "$nearSphere": {
                    "$geometry": {
                        "type": "Point",
                        "coordinates": [-46.752177, -23.6758195],
                    },
                    "$maxDistance": 50,
                }
            }
        }
    )
    assert [doc["vehicle_id"] for doc in near] == ["7314"]


@pytest.mark.integration
def test_ten_thousand_readings_in_one_call(mongo_db):
    store.ensure_indexes(mongo_db)
    base = dt.datetime(2026, 12, 17, 17, 0, tzinfo=UTC)
    readings = [
        _reading(vehicle_id=str(n), captured_at=base + dt.timedelta(seconds=n))
        for n in range(10_000)
    ]
    readings[-1] = _reading(vehicle_id="0", captured_at=base, route="X-10")

    result = store.upsert_readings(mongo_db, readings)
    again = store.upsert_readings(mongo_db, readings)

    assert result.inserted == 9_999
    assert result.conflicts == [readings[-1]]
    assert again == store.UpsertResult(
        inserted=0, unchanged=9_999, conflicts=[readings[-1]]
    )
    assert mongo_db[store.READINGS].count_documents({}) == 9_999
