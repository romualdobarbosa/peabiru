"""Tests for the typed predictions and their match with the GTFS stops."""

import datetime as dt
import gzip
import json
import pathlib
from typing import Any

from bson import json_util
import pandas as pd
import pyarrow.parquet as pq
import pytest

from peabiru.collector import export
from peabiru.collector import models
from peabiru.collector import predictions as bronze
from peabiru.silver import predictions
from peabiru.silver import stage

RUN_ID = "teste-previsoes-2026-12-18"
QUERIED_AT = dt.datetime(2026, 12, 18, 19, 4, 36, 625000, tzinfo=dt.UTC)
ARRIVAL_AT = dt.datetime(2026, 12, 18, 19, 19, tzinfo=dt.UTC)
READ_COLUMNS = [
    "prediction_id",
    "vehicle_id",
    "route_id",
    "direction_id",
    "api_stop_id",
    "queried_at",
    "arrival_at",
]


def _prediction(
    vehicle_id: str = "11755",
    minute: int = 0,
    *,
    route: str = "917H-10",
    direction: int = 1,
    stop_id: int = 260016732,
) -> dict[str, Any]:
    """A bronze document, as the collector writes it."""
    queried_at = QUERIED_AT + dt.timedelta(minutes=minute)
    return bronze.prediction_document(
        bronze.Prediction(
            vehicle_id=vehicle_id,
            stop_id=stop_id,
            queried_at=queried_at,
            route=route,
            route_code=33224,
            direction=direction,
            stop_name="",
            stop_location=models.Point(coordinates=(-46.666878, -23.555594)),
            arrival_at=ARRIVAL_AT,
            accessible=True,
            captured_at=queried_at - dt.timedelta(seconds=35),
            location=models.Point(coordinates=(-46.65401, -23.563837)),
            lineage=models.Lineage(
                collection_run_id=RUN_ID,
                snapshot_id=f"{RUN_ID}:33224:{queried_at.isoformat()}",
                snapshot_hr="16:04",
                received_at=queried_at,
            ),
        )
    )


def _write_export(
    root: pathlib.Path,
    documents: list[dict[str, Any]],
    *,
    count: int | None = None,
) -> pathlib.Path:
    """Writes the files of an export that the predictions come from."""
    directory = root / RUN_ID
    directory.mkdir(parents=True)
    lines = [
        json_util.dumps(document, json_options=export.JSON_OPTIONS) + "\n"
        for document in documents
    ]
    (directory / "predictions.jsonl.gz").write_bytes(
        gzip.compress("".join(lines).encode(), mtime=0)
    )
    entry = {"count": len(documents) if count is None else count}
    (directory / "manifest.json").write_text(
        json.dumps({"files": {"predictions.jsonl.gz": entry}}),
        encoding="utf-8",
    )
    return directory


def _read(root: pathlib.Path, *documents: dict[str, Any]) -> pd.DataFrame:
    return predictions.read_predictions(_write_export(root, list(documents)))


def _stops(*rows: tuple[str, int, str]) -> pd.DataFrame:
    """Stops with the columns the match uses."""
    return pd.DataFrame(
        rows, columns=["route_id", "direction_id", "stop_id"]
    ).astype({"route_id": "str", "direction_id": "int64", "stop_id": "str"})


def test_values_come_from_the_document(tmp_path):
    document = _prediction(direction=2)

    row = _read(tmp_path, document).iloc[0]

    assert row.to_dict() == {
        "prediction_id": document["_id"],
        "vehicle_id": "11755",
        "route_id": "917H-10",
        "direction_id": 1,
        "api_stop_id": "260016732",
        "queried_at": QUERIED_AT,
        "arrival_at": ARRIVAL_AT,
    }


def test_api_direction_becomes_direction_id(tmp_path):
    frame = _read(
        tmp_path, _prediction("1", direction=1), _prediction("2", direction=2)
    )

    assert frame["direction_id"].tolist() == [0, 1]


def test_predictions_are_sorted_by_vehicle_and_query(tmp_path):
    documents = [
        _prediction(vehicle, minute, stop_id=stop_id)
        for vehicle in ("2", "1")
        for minute in (1, 0)
        for stop_id in (20, 10)
    ]

    frame = _read(tmp_path / "a", *documents)

    keys = ["vehicle_id", "queried_at", "prediction_id"]
    assert len(frame) == len(documents)
    pd.testing.assert_frame_equal(
        frame, frame.sort_values(keys, ignore_index=True)
    )
    pd.testing.assert_frame_equal(
        frame, _read(tmp_path / "b", *documents[::-1])
    )


def test_run_without_predictions_has_the_same_columns(tmp_path):
    stops = _stops(("917H-10", 0, "260016732"))
    empty = _read(tmp_path / "a")
    some = _read(tmp_path / "b", _prediction())

    assert empty.empty
    assert list(empty.columns) == READ_COLUMNS
    pd.testing.assert_series_equal(empty.dtypes, some.dtypes)

    matched = predictions.match_stops(empty, stops, stops)
    reference = predictions.match_stops(some, stops, stops)
    matched.to_parquet(tmp_path / "empty.parquet", index=False)
    reference.to_parquet(tmp_path / "some.parquet", index=False)
    written = pq.read_schema(tmp_path / "empty.parquet")
    assert written.equals(pq.read_schema(tmp_path / "some.parquet"))
    assert list(matched.columns) == [*READ_COLUMNS, "stop_id", "stop_match"]
    assert set(predictions.count_matches(matched).values()) == {0}


def test_export_without_the_predictions_file_fails(tmp_path):
    source = _write_export(tmp_path, [])
    (source / "manifest.json").write_text('{"files": {}}', encoding="utf-8")

    with pytest.raises(stage.StageError, match=r"no predictions\.jsonl\.gz"):
        predictions.read_predictions(source)


def test_count_different_from_the_manifest_fails(tmp_path):
    source = _write_export(tmp_path, [_prediction()], count=5)

    with pytest.raises(stage.StageError, match=r"1 predictions.*manifest.*5"):
        predictions.read_predictions(source)


@pytest.mark.parametrize("direction", [0, 3])
def test_unknown_direction_fails(tmp_path, direction):
    document = _prediction() | {"direction": direction}

    with pytest.raises(stage.StageError, match=f"direction {direction}"):
        _read(tmp_path, document)


def test_missing_field_fails(tmp_path):
    document = _prediction()
    del document["arrival_at"]

    with pytest.raises(stage.StageError, match="arrival_at"):
        _read(tmp_path, _prediction("1"), document)


def test_stop_of_the_route_direction_matches(tmp_path):
    frame = _read(tmp_path, _prediction(direction=2, stop_id=20))
    stops = _stops(("917H-10", 0, "10"), ("917H-10", 1, "20"))

    row = predictions.match_stops(frame, stops, stops).iloc[0]

    assert (row["stop_id"], row["stop_match"]) == ("20", predictions.MATCHED)


def test_unmatched_stops_are_null_and_keep_the_api_code(tmp_path):
    frame = _read(
        tmp_path,
        _prediction("1", stop_id=99),
        _prediction("2", stop_id=20),  # The other direction of the route.
        _prediction("3", stop_id=30),  # Only another route stops there.
    )
    stops = _stops(
        ("917H-10", 0, "10"), ("917H-10", 1, "20"), ("8000-10", 0, "30")
    )

    matched = predictions.match_stops(frame, stops, stops)

    assert matched["stop_id"].isna().all()
    assert matched["api_stop_id"].tolist() == ["99", "20", "30"]
    assert matched["stop_match"].tolist() == [
        predictions.STOP_NOT_IN_GTFS,
        predictions.STOP_NOT_IN_ROUTE_DIRECTION,
        predictions.STOP_NOT_IN_ROUTE_DIRECTION,
    ]


def test_excluded_route_is_not_taken_for_an_unknown_stop(tmp_path):
    # 1012-10 has one GTFS direction and the split left it out.
    frame = _read(
        tmp_path,
        _prediction("1", route="1012-10", direction=2, stop_id=10),
        _prediction("2", route="1012-10", stop_id=99),
        _prediction("3", route="1012-10", stop_id=30),
    )
    reference = _stops(("1012-10", 0, "10"), ("8000-10", 0, "30"))
    stops = _stops(("8000-10", 0, "30"))

    matched = predictions.match_stops(frame, stops, reference)

    assert matched["stop_id"].isna().all()
    assert matched["stop_match"].tolist() == [
        predictions.ROUTE_EXCLUDED,
        predictions.STOP_NOT_IN_GTFS,
        predictions.STOP_NOT_IN_ROUTE_DIRECTION,
    ]


def test_cut_route_matches_by_the_half_not_by_the_gtfs_direction(tmp_path):
    frame = _read(
        tmp_path, _prediction(route="1012-10", direction=2, stop_id=20)
    )
    reference = _stops(("1012-10", 0, "10"), ("1012-10", 0, "20"))
    stops = _stops(("1012-10", 0, "10"), ("1012-10", 1, "20"))

    matched = predictions.match_stops(frame, stops, reference)

    assert matched["stop_id"].tolist() == ["20"]


def test_stop_visited_twice_does_not_repeat_the_prediction(tmp_path):
    frame = _read(tmp_path, _prediction(stop_id=10))
    stops = _stops(("917H-10", 0, "10"), ("917H-10", 0, "10"))

    assert len(predictions.match_stops(frame, stops, stops)) == 1


def test_count_matches_lists_every_case(tmp_path):
    frame = _read(
        tmp_path,
        _prediction("1", stop_id=10),
        _prediction("2", stop_id=10),
        _prediction("3", stop_id=99),
    )
    stops = _stops(("917H-10", 0, "10"))

    counts = predictions.count_matches(
        predictions.match_stops(frame, stops, stops)
    )

    assert counts == {
        "matched": 2,
        "stop_not_in_gtfs": 1,
        "route_excluded": 0,
        "stop_not_in_route_direction": 0,
    }
