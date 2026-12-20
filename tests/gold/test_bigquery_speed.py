"""The speeds of dbt against the independent account, over the sample.

``peabiru load`` and ``dbt build`` must have run on the dataset of the sample.
Nothing is written to BigQuery here. The routes compared are the ones loaded.
"""

import pathlib

from google.cloud import bigquery
import pandas as pd
import pytest

from gold import expected
from peabiru import config
from peabiru.gold import load

DATA = pathlib.Path(__file__).parents[2] / "data"
SAMPLE = DATA / "silver" / "amostra-2026-12-18"
REFERENCE = DATA / "reference"

pytestmark = [
    pytest.mark.bigquery,
    pytest.mark.skipif(
        not (SAMPLE.is_dir() and REFERENCE.is_dir()),
        reason=f"needs the local sample, out of git: {SAMPLE} and {REFERENCE}",
    ),
]

KEYS = {
    "route_speed_hourly": ["route_id", "direction_id", "local_date", "hour"],
    "corridor_speed_hourly": ["corridor_id", "local_date", "hour"],
}
COUNTS = ["movement_count", "too_fast_count"]
MEASURES = ["distance_m", "duration_secs", "speed_kmh"]

# Adding up floats in another order changes only the last digits: the largest
# relative difference seen was 5e-15. One movement more or less would change a
# sum, and its count, by far more than this.
TOLERANCE = 1e-9

# Stands for the null corridor, so that the rows can be sorted and compared.
OUTSIDE = -1


@pytest.fixture(scope="module")
def client():
    project = config.GoldSettings().gcp_project
    with bigquery.Client(project=project, location=load.LOCATION) as client:
        yield client


@pytest.fixture(scope="module")
def dataset() -> str:
    return load.dataset_name(SAMPLE.name)


@pytest.fixture(scope="module")
def speeds(client, dataset) -> expected.Speeds:
    query = f"SELECT DISTINCT route_id FROM {dataset}.src_route_directions"
    routes = [row.route_id for row in client.query_and_wait(query)]
    assert routes
    return expected.speeds(expected.read_run(SAMPLE, REFERENCE, routes=routes))


def _comparable(rows: pd.DataFrame, table: str) -> pd.DataFrame:
    rows = rows[[*KEYS[table], *COUNTS, *MEASURES]].copy()
    # DuckDB gives the date as a timestamp at midnight, BigQuery as a date.
    rows["local_date"] = pd.to_datetime(rows["local_date"]).dt.date
    if "corridor_id" in rows:
        rows["corridor_id"] = rows["corridor_id"].fillna(OUTSIDE)
    whole = [c for c in rows if c in {"direction_id", "corridor_id", "hour"}]
    rows = rows.astype(
        dict.fromkeys([*whole, *COUNTS], "int64")
        | dict.fromkeys(MEASURES, "float64")
    )
    return rows.set_index(KEYS[table]).sort_index()


@pytest.mark.parametrize("table", list(KEYS))
def test_speeds_match_the_independent_account(client, dataset, speeds, table):
    rows = client.query_and_wait(f"SELECT * FROM {dataset}.{table}")
    actual = _comparable(pd.DataFrame([dict(row) for row in rows]), table)
    wanted = _comparable(getattr(speeds, table), table)

    assert not wanted.empty
    pd.testing.assert_index_equal(actual.index, wanted.index)
    pd.testing.assert_frame_equal(actual[COUNTS], wanted[COUNTS])
    pd.testing.assert_frame_equal(
        actual[MEASURES], wanted[MEASURES], rtol=TOLERANCE, atol=TOLERANCE
    )
