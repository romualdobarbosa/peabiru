"""The waits of dbt against the independent account, over the sample."""

import pandas as pd
import pytest

from gold import expected
from peabiru.silver import build

pytestmark = pytest.mark.bigquery

# The sequence, and not the stop, tells two visits to the same stop apart.
PASSAGE = ["trip_key", "stop_sequence"]
KEYS = {
    "stop_passages": PASSAGE,
    "headways": PASSAGE,
    "route_wait_hourly": ["route_id", "direction_id", "local_date", "hour"],
}
EXACT = {
    "stop_passages": [
        "vehicle_id",
        "route_id",
        "direction_id",
        "stop_id",
        "is_repeated",
    ],
    "headways": [
        "vehicle_id",
        "route_id",
        "direction_id",
        "stop_id",
        "local_date",
        "hour",
        "scheduled_headway_secs",
        "is_out_of_service",
        "is_near_terminal",
    ],
    "route_wait_hourly": ["headway_count", "bunched_count", "gap_count"],
}
INSTANTS = {
    "stop_passages": ["passed_at"],
    "headways": ["previous_passed_at", "passed_at"],
    "route_wait_hourly": [],
}
MEASURES = {
    "stop_passages": [],
    "headways": ["headway_secs"],
    "route_wait_hourly": [
        "headway_sum_secs",
        "headway_sq_sum",
        "scheduled_product_sum",
        "median_headway_secs",
        "average_wait_secs",
        "scheduled_wait_secs",
        "bunched_share",
        "gap_share",
    ],
}

# Both accounts interpolate and then round to the microsecond, the precision of
# a timestamp, so an instant may fall one apart and a headway, two. In the ten
# routes of ADR 0007 every instant was equal.
INSTANT_TOLERANCE = pd.Timedelta(microseconds=1)
HEADWAY_TOLERANCE_SECS = 2.5e-6

# The hourly sums carry that rounding, and the order of the additions. The
# largest relative difference seen was 3e-15. One headway more or less would
# change a sum, and its count, by far more than this.
HOURLY_TOLERANCE = 1e-7


@pytest.fixture(scope="module")
def waits(sample_run) -> expected.Waits:
    return expected.waits(sample_run)


@pytest.fixture(scope="module")
def trip_keys(sample_dir) -> pd.Series:
    """The ``trip_key`` of each ``trip_id``, by the rule of ``gold.load``."""
    trip_ids = pd.read_parquet(
        sample_dir / build.TRIPS_FILE, columns=["trip_id"]
    )["trip_id"]
    ordered = sorted(trip_ids)
    return pd.Series(range(1, len(ordered) + 1), index=ordered)


def _comparable(rows: pd.DataFrame, table: str) -> pd.DataFrame:
    columns = [*KEYS[table], *EXACT[table], *INSTANTS[table], *MEASURES[table]]
    rows = rows[columns].copy()
    if "local_date" in rows:
        # DuckDB gives the date as a timestamp at midnight, BigQuery as a date.
        rows["local_date"] = pd.to_datetime(rows["local_date"]).dt.date
    for column in INSTANTS[table]:
        rows[column] = pd.to_datetime(rows[column], utc=True).astype(
            "datetime64[us, UTC]"
        )
    texts = {"route_id", "vehicle_id", "stop_id", "local_date"}
    whole = [c for c in [*KEYS[table], *EXACT[table]] if c not in texts]
    types = (
        dict.fromkeys(whole, "Int64")
        | dict.fromkeys(MEASURES[table], "float64")
        | dict.fromkeys(texts & set(rows), "object")
    )
    return rows.astype(types).set_index(KEYS[table]).sort_index()


@pytest.mark.parametrize("table", list(KEYS))
def test_waits_match_the_independent_account(
    client, dataset, waits, trip_keys, table
):
    rows = client.query_and_wait(f"SELECT * FROM {dataset}.{table}")
    actual = _comparable(pd.DataFrame([dict(row) for row in rows]), table)
    wanted = getattr(waits, table)
    if "trip_id" in wanted:
        wanted = wanted.assign(trip_key=wanted["trip_id"].map(trip_keys))
    wanted = _comparable(wanted, table)

    assert not wanted.empty
    assert wanted.index.is_unique
    pd.testing.assert_index_equal(actual.index, wanted.index)
    pd.testing.assert_frame_equal(actual[EXACT[table]], wanted[EXACT[table]])
    for column in INSTANTS[table]:
        apart = (actual[column] - wanted[column]).abs()
        assert apart.max() <= INSTANT_TOLERANCE, column
    is_hourly = table == "route_wait_hourly"
    pd.testing.assert_frame_equal(
        actual[MEASURES[table]],
        wanted[MEASURES[table]],
        rtol=HOURLY_TOLERANCE if is_hourly else 0,
        atol=0 if is_hourly else HEADWAY_TOLERANCE_SECS,
    )
