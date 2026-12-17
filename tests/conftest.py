"""Shared fixtures.

Integration fixtures need the services from ``compose.yaml``
(``docker compose up -d mongo redis``). Each test gets its own database,
dropped at the end, so tests never see each other's data nor the data of a
real collection run.
"""

from collections.abc import Iterator
import os
import uuid

import pymongo
import pymongo.database
import pymongo.errors
import pytest

_DEFAULT_MONGO_URI = "mongodb://localhost:27017"


@pytest.fixture(scope="session")
def mongo_client() -> Iterator[pymongo.MongoClient]:
    """Client for the local Mongo; fails fast if it is not running."""
    uri = os.environ.get("MONGO_URI", _DEFAULT_MONGO_URI)
    client: pymongo.MongoClient = pymongo.MongoClient(
        uri, serverSelectionTimeoutMS=2000, tz_aware=True
    )
    try:
        client.admin.command("ping")
    except pymongo.errors.PyMongoError as error:
        client.close()
        pytest.fail(
            f"Mongo not reachable at {uri} ({error}). "
            "Run `docker compose up -d mongo redis`."
        )
    yield client
    client.close()


@pytest.fixture
def mongo_db(
    mongo_client: pymongo.MongoClient,
) -> Iterator[pymongo.database.Database]:
    """Empty database with a unique name, dropped after the test."""
    name = f"peabiru_test_{uuid.uuid4().hex[:12]}"
    yield mongo_client[name]
    mongo_client.drop_database(name)
