"""What the comparisons of dbt with the independent account share.

``peabiru load`` and ``dbt build`` must have run on the dataset of the sample.
Nothing is written to BigQuery here. The routes compared are the ones loaded.
"""

import pathlib

from google.cloud import bigquery
import pytest

from gold import expected
from peabiru import config
from peabiru.gold import load

DATA = pathlib.Path(__file__).parents[2] / "data"
SAMPLE = DATA / "silver" / "amostra-2026-12-18"
# The GTFS of the sample. data/reference has the one of the latest collection.
REFERENCE = DATA / "reference-2026-12-18"


@pytest.fixture(scope="session")
def sample_dir() -> pathlib.Path:
    if not (SAMPLE.is_dir() and REFERENCE.is_dir()):
        pytest.skip(
            f"needs the local sample, out of git: {SAMPLE} and {REFERENCE}"
        )
    return SAMPLE


@pytest.fixture(scope="session")
def dataset(sample_dir) -> str:
    return load.dataset_name(sample_dir.name)


@pytest.fixture(scope="session")
def client(sample_dir):  # Skips before asking for a login.
    project = config.GoldSettings().gcp_project
    with bigquery.Client(project=project, location=load.LOCATION) as client:
        yield client


@pytest.fixture(scope="session")
def sample_run(client, dataset, sample_dir) -> expected.Run:
    query = f"SELECT DISTINCT route_id FROM {dataset}.src_route_directions"
    routes = [row.route_id for row in client.query_and_wait(query)]
    assert routes
    return expected.read_run(sample_dir, REFERENCE, routes=routes)
