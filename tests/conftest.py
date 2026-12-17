"""Shared fixtures.

Integration fixtures need the services from ``compose.yaml``
(``docker compose up -d mongo redis``). Each test gets its own database,
dropped at the end, so tests never see each other's data nor the data of a
real collection run. Redis tests get a unique key prefix instead, and every
key under it is deleted at the end.
"""

from collections.abc import Iterator
import os
import uuid

import pymongo
import pymongo.database
import pymongo.errors
import pytest
import redis

_DEFAULT_MONGO_URI = "mongodb://localhost:27017"
_DEFAULT_REDIS_URL = "redis://localhost:6379/0"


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


@pytest.fixture(scope="session")
def redis_client() -> Iterator[redis.Redis]:
    """Client for the local Redis; fails fast if it is not running."""
    url = os.environ.get("REDIS_URL", _DEFAULT_REDIS_URL)
    client = redis.Redis.from_url(
        url, decode_responses=True, socket_timeout=2, socket_connect_timeout=2
    )
    try:
        client.ping()
    except redis.RedisError as error:
        client.close()
        pytest.fail(
            f"Redis not reachable at {url} ({error}). "
            "Run `docker compose up -d mongo redis`."
        )
    yield client
    client.close()


@pytest.fixture
def redis_prefix(redis_client: redis.Redis) -> Iterator[str]:
    """Unique key prefix; every key under it is deleted after the test."""
    prefix = f"peabiru_test:{uuid.uuid4().hex[:12]}"
    yield prefix
    keys = list(redis_client.scan_iter(match=f"{prefix}:*"))
    if keys:
        redis_client.delete(*keys)
