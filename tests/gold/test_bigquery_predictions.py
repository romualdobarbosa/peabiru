"""The predictions of dbt against an independent account, over a test run.

The run is ``teste-previsoes-2026-12-18``, 10 minutes with predictions. Its
silver must be in data/silver, and ``peabiru load`` and ``dbt build`` must have
run on its dataset. Nothing is written to BigQuery here.

The account below is written from item 8 of docs/spec/SPEC-gold.md, not from
the dbt models. It takes the passages from ``expected.waits``, the independent
account of the passages, and does the rest in pandas.
"""

import pathlib

from google.cloud import bigquery
import numpy as np
import pandas as pd
import pytest

from gold import conftest
from gold import expected
from peabiru import config
from peabiru.gold import load
from peabiru.silver import build

pytestmark = pytest.mark.bigquery

RUN = conftest.DATA / "silver" / "teste-previsoes-2026-12-18"

# Upper ends of the lead time bands, in minutes, each one included.
LEAD_BANDS_MIN = [5, 10, 20, 40]

# The columns that tell one prediction from another in this run.
PREDICTION = [
    "vehicle_id",
    "route_id",
    "direction_id",
    "stop_id",
    "queried_at",
    "arrival_at",
]
EXACT = ["trip_key", "stop_sequence", "lead_from_min", "lead_to_min"]

# Both accounts round the passage to the microsecond, so it may fall one apart,
# and the error with it.
INSTANT_TOLERANCE = pd.Timedelta(microseconds=1)
SECONDS_TOLERANCE = 2.5e-6


@pytest.fixture(scope="module")
def run_dir() -> pathlib.Path:
    if not (RUN.is_dir() and conftest.REFERENCE.is_dir()):
        pytest.skip(f"needs the local silver, out of git: {RUN}")
    return RUN


@pytest.fixture(scope="module")
def run_dataset(run_dir) -> str:
    return load.dataset_name(run_dir.name)


@pytest.fixture(scope="module")
def run_client(run_dir):  # Skips before asking for a login.
    project = config.GoldSettings().gcp_project
    with bigquery.Client(project=project, location=load.LOCATION) as client:
        yield client


def _account(run_dir: pathlib.Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Works out ``prediction_errors`` and ``prediction_accuracy``."""
    run = expected.read_run(run_dir, conftest.REFERENCE)
    passages = expected.waits(run).stop_passages
    trip_ids = sorted(
        pd.read_parquet(run_dir / build.TRIPS_FILE, columns=["trip_id"])[
            "trip_id"
        ]
    )
    trip_keys = pd.Series(range(1, len(trip_ids) + 1), index=trip_ids)
    passages["trip_key"] = passages["trip_id"].map(trip_keys)
    passages["passed_at"] = _utc(passages["passed_at"])

    predictions = pd.read_parquet(
        run_dir / build.PREDICTIONS_FILE, columns=PREDICTION
    )
    for column in ("queried_at", "arrival_at"):
        predictions[column] = _utc(predictions[column])
    predictions = predictions.reset_index(drop=True)
    ended_at = _utc(run.readings["captured_at"]).max()

    # A stop the route direction visits twice is left out.
    visits = run.stops.groupby(
        ["route_id", "direction_id", "stop_id"], as_index=False
    ).size()
    predictions = predictions.merge(
        visits, on=["route_id", "direction_id", "stop_id"], how="left"
    ).set_axis(predictions.index)
    is_single = predictions["size"].eq(1)

    # The first passage of the vehicle at the stop at or after the query,
    # repeated ones left out.
    candidates = (
        predictions[is_single]
        .reset_index(names="row")
        .merge(
            passages[~passages["is_repeated"]],
            on=["vehicle_id", "route_id", "direction_id", "stop_id"],
        )
    )
    candidates = candidates[candidates["passed_at"] >= candidates["queried_at"]]
    first = (
        candidates.sort_values(["passed_at", "trip_key"])
        .drop_duplicates("row")
        .set_index("row")[["trip_key", "stop_sequence", "passed_at"]]
    )
    errors = predictions.join(first)

    has_passage = errors["passed_at"].notna()
    # The first reason that holds wins. A passage beats the last two, and the
    # first two never have one.
    reason = np.select(
        [
            errors["stop_id"].isna(),
            errors["size"].gt(1),
            errors["arrival_at"] > ended_at,
        ],
        ["stop_not_found", "stop_visited_twice", "after_collection_end"],
        "vehicle_did_not_pass",
    )
    errors["missing_reason"] = pd.Series(reason, index=errors.index).where(
        ~has_passage
    )
    errors["error_secs"] = (
        errors["passed_at"] - errors["arrival_at"]
    ).dt.total_seconds()
    errors["lead_secs"] = (
        errors["arrival_at"] - errors["queried_at"]
    ).dt.total_seconds()
    edges = [-np.inf, *(60 * m for m in LEAD_BANDS_MIN), np.inf]
    band = pd.cut(errors["lead_secs"], edges, right=True, labels=False)
    errors["lead_from_min"] = band.map(dict(enumerate([0, *LEAD_BANDS_MIN])))
    errors["lead_to_min"] = band.map(dict(enumerate(LEAD_BANDS_MIN)))

    errors["abs_error_secs"] = errors["error_secs"].abs()
    accuracy = errors.groupby(["route_id", "lead_from_min"]).agg(
        lead_to_min=("lead_to_min", "first"),
        prediction_count=("vehicle_id", "size"),
        with_passage_count=("passed_at", "count"),
        median_error_secs=("error_secs", "median"),
        median_abs_error_secs=("abs_error_secs", "median"),
    )
    accuracy["without_passage_count"] = (
        accuracy["prediction_count"] - accuracy["with_passage_count"]
    )
    return errors, accuracy


def _utc(column: pd.Series) -> pd.Series:
    return pd.to_datetime(column, utc=True).astype("datetime64[us, UTC]")


def _query(client: bigquery.Client, sql: str) -> pd.DataFrame:
    return pd.DataFrame([dict(row) for row in client.query_and_wait(sql)])


@pytest.fixture(scope="module")
def account(run_dir):
    return _account(run_dir)


def test_prediction_errors_match_the_independent_account(
    run_client, run_dataset, account
):
    wanted = account[0]
    actual = _query(
        run_client, f"SELECT * FROM {run_dataset}.prediction_errors"
    )
    for frame in (wanted, actual):
        for column in ("queried_at", "arrival_at", "passed_at"):
            frame[column] = _utc(frame[column])
    wanted = wanted.set_index(PREDICTION).sort_index()
    actual = actual.set_index(PREDICTION).sort_index()

    assert len(wanted) == 18070
    assert wanted.index.is_unique
    pd.testing.assert_index_equal(actual.index, wanted.index)
    pd.testing.assert_series_equal(
        actual["missing_reason"].fillna("passage"),
        wanted["missing_reason"].fillna("passage"),
    )
    pd.testing.assert_frame_equal(
        actual[EXACT].astype("Int64"), wanted[EXACT].astype("Int64")
    )
    apart = (actual["passed_at"] - wanted["passed_at"]).abs()
    assert apart.max() <= INSTANT_TOLERANCE
    for column in ("error_secs", "lead_secs"):
        pd.testing.assert_series_equal(
            actual[column].astype("float64"),
            wanted[column].astype("float64"),
            rtol=0,
            atol=SECONDS_TOLERANCE,
        )


def test_prediction_accuracy_matches_the_independent_account(
    run_client, run_dataset, account
):
    wanted = account[1]
    actual = _query(
        run_client, f"SELECT * FROM {run_dataset}.prediction_accuracy"
    ).set_index(["route_id", "lead_from_min"])
    actual = actual.sort_index()
    counts = [
        "lead_to_min",
        "prediction_count",
        "with_passage_count",
        "without_passage_count",
    ]
    medians = ["median_error_secs", "median_abs_error_secs"]

    assert not wanted.empty
    pd.testing.assert_index_equal(
        actual.index, wanted.index, check_exact=True, exact=False
    )
    pd.testing.assert_frame_equal(
        actual[counts].astype("Int64"), wanted[counts].astype("Int64")
    )
    pd.testing.assert_frame_equal(
        actual[medians].astype("float64"),
        wanted[medians].astype("float64"),
        rtol=0,
        atol=SECONDS_TOLERANCE,
    )
