"""The API token never leaves the login request.

A simulated collection runs the whole collector (API client with login,
positions, predictions, Redis, metrics, GTFS check and export) with a long
fake token, through the error paths that log: a login answering ``false``,
a login timeout, a 401 that forces a new login, network errors, 5xx and
invalid JSON. The token, and obvious variants of it, must then be absent
from the logs, the metrics, every Mongo document, every Redis key under the
test prefix and every exported file.

``tests/fixtures`` cannot be searched for the real token, since the tests
never read ``.env``. Instead no fixture may hold anything shaped like an
SPTrans token (64 hexadecimal characters).
"""

import base64
import datetime as dt
import gzip
import logging
import pathlib
import re
import secrets
from typing import Any
import urllib.parse
import zipfile

from bson import json_util
import httpx
from opentelemetry.sdk import metrics as sdk_metrics
from opentelemetry.sdk import resources
from opentelemetry.sdk.metrics import export as metrics_export
import pymongo.database
import pytest
import redis

from collector import fake_api
from collector import scripted_run
from peabiru import config
from peabiru.collector import api
from peabiru.collector import export
from peabiru.collector import gtfs
from peabiru.collector import live
from peabiru.collector import loop
from peabiru.collector import predictions
from peabiru.collector import telemetry

TOKEN = secrets.token_hex(32)
"""Same shape as an SPTrans token, unique per test session."""
RUN_ID = scripted_run.RUN_ID
DURATION = dt.timedelta(minutes=2)
GTFS_MINI = fake_api.FIXTURES / "gtfs_mini"
TOKEN_SHAPE = re.compile(rb"(?<![0-9A-Fa-f])[0-9A-Fa-f]{64}(?![0-9A-Fa-f])")


def _variants(token: str) -> dict[str, str]:
    """The token and the obvious ways it could show up transformed."""
    return {
        "token": token,
        "url-encoded": urllib.parse.quote_plus(token),
        "upper case": token.upper(),
        "first 16 chars": token[:16],
        "last 16 chars": token[-16:],
        "base64": base64.b64encode(token.encode()).decode(),
    }


def _leaks(token: str, haystack: str) -> list[str]:
    """Names of the token variants found in ``haystack``."""
    return [
        name
        for name, variant in _variants(token).items()
        if variant in haystack
    ]


def _timeout(request: httpx.Request) -> httpx.Response:
    # The message holds the full URL, as httpx's own errors may.
    raise httpx.ConnectTimeout(f"timed out: {request.url}", request=request)


def _network_error(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError(
        f"connection reset: {request.url}", request=request
    )


def _login_false(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=False)


def _unauthorized(request: httpx.Request) -> httpx.Response:
    return httpx.Response(401, json={"Message": "denied"})


def _invalid_json(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, content=b"<html>not json</html>")


def _server_error(request: httpx.Request) -> httpx.Response:
    return httpx.Response(503, text="unavailable")


def _gtfs_dir(tmp_path: pathlib.Path) -> pathlib.Path:
    """``data/raw/gtfs`` with a valid GTFS zip of the run day."""
    directory = tmp_path / "gtfs"
    directory.mkdir()
    with zipfile.ZipFile(directory / f"{RUN_ID}.zip", "w") as archive:
        for path in sorted(GTFS_MINI.iterdir()):
            archive.write(path, path.name)
    return directory


def _metrics_text(reader: metrics_export.InMemoryMetricReader) -> str:
    """Names, attributes, values and resource of every metric collected."""
    data = reader.get_metrics_data()
    assert data is not None
    return data.to_json()


def _mongo_text(db: pymongo.database.Database) -> str:
    """Every document and index of every collection, as extended JSON."""
    parts = []
    for name in sorted(db.list_collection_names()):
        parts.append(name)
        parts.append(json_util.dumps(list(db[name].find())))
        parts.append(json_util.dumps(db[name].index_information()))
    return "\n".join(parts)


def _redis_text(client: redis.Redis, prefix: str) -> str:
    """Every key under ``prefix`` and its value, whatever the type."""
    parts = []
    for key in sorted(client.scan_iter(match=f"{prefix}:*")):
        kind = client.type(key)
        value: Any
        if kind == "hash":
            value = client.hgetall(key)
        elif kind == "zset":
            value = client.zrange(key, 0, -1, withscores=True)
        elif kind == "set":
            value = sorted(client.smembers(key))
        elif kind == "list":
            value = client.lrange(key, 0, -1)
        else:
            value = client.get(key)
        parts.append(f"{key} {kind} {value!r}")
    return "\n".join(parts)


def _export_text(directory: pathlib.Path) -> str:
    """Every exported file, decompressed, with its path."""
    parts = []
    for path in sorted(directory.rglob("*")):
        if not path.is_file():
            continue
        parts.append(str(path.relative_to(directory)))
        if path.suffix == ".gz":
            parts.append(gzip.decompress(path.read_bytes()).decode("utf-8"))
        elif path.suffix == ".zip":
            with zipfile.ZipFile(path) as archive:
                for name in archive.namelist():
                    parts.append(name)
                    parts.append(archive.read(name).decode("utf-8"))
        else:
            parts.append(path.read_text(encoding="utf-8"))
    return "\n".join(parts)


def _scripted_api(clock: fake_api.FakeClock) -> fake_api.FakeApi:
    """The fake API with every error path the client logs."""
    olho_vivo = fake_api.FakeApi(
        scripted_run.ScriptedPositions(clock),
        fake_api.AdvancingPredictions(clock),
    )
    olho_vivo.on_request = lambda request: clock.advance(scripted_run.REQUEST_S)

    def login_checking_token(request: httpx.Request) -> httpx.Response:
        assert request.url.params["token"] == TOKEN
        return olho_vivo.login_ok(request)

    # First login answers false, the second times out, then they succeed.
    olho_vivo.login_script = [_login_false, _timeout] + [
        login_checking_token
    ] * 10
    olho_vivo.positions_script = [
        olho_vivo.positions_ok,
        _unauthorized,  # forces a new login
        _invalid_json,
        _network_error,
        _server_error,
    ]
    olho_vivo.predictions_script = [_invalid_json]
    return olho_vivo


@pytest.mark.integration
def test_token_does_not_leak_from_a_collection(
    mongo_db: pymongo.database.Database,
    redis_client: redis.Redis,
    redis_prefix: str,
    tmp_path: pathlib.Path,
    caplog: pytest.LogCaptureFixture,
):
    caplog.set_level(logging.DEBUG)
    for name in ("httpx", "httpcore", "peabiru"):
        caplog.set_level(logging.DEBUG, logger=name)
    settings = config.Settings(
        _env_file=None,
        sptrans_token=TOKEN,
        prediction_routes=[fake_api.PREDICTIONS_ROUTE],
    )
    gtfs_dir = _gtfs_dir(tmp_path)
    clock = fake_api.FakeClock(scripted_run.START)
    olho_vivo = _scripted_api(clock)
    reader = metrics_export.InMemoryMetricReader()
    provider = sdk_metrics.MeterProvider(
        metric_readers=[reader],
        resource=resources.Resource.create(
            {
                resources.SERVICE_NAME: telemetry.SERVICE_NAME,
                "peabiru.collection_run_id": RUN_ID,
            }
        ),
    )
    positions = live.LivePositions(
        redis_client,
        stopped_after_s=settings.stopped_after_s,
        prefix=redis_prefix,
    )

    def fleet_counts() -> telemetry.FleetCounts:
        counts = positions.counts(now=clock.now())
        return telemetry.FleetCounts(counts.active, counts.stopped)

    # The same wiring as loop.collect, with fakes for the outside world.
    gtfs.check_day(gtfs_dir, now=clock.now())
    metrics = telemetry.CollectorMetrics(
        provider.get_meter(telemetry.METER_NAME), fleet_counts=fleet_counts
    )
    transport = telemetry.InstrumentedTransport(
        httpx.MockTransport(olho_vivo), metrics, monotonic=clock.monotonic
    )
    with api.OlhoVivoClient.from_settings(
        settings, transport=transport, sleep=clock.sleep
    ) as client:
        client_repr = repr(client)
        poller = predictions.Poller(
            client,
            predictions.MongoSink(mongo_db),
            routes=settings.prediction_routes,
            collection_run_id=RUN_ID,
            now=clock.now,
            monotonic=clock.monotonic,
        )
        loop.Collector(
            client,
            loop.MongoSink(mongo_db),
            collection_run_id=RUN_ID,
            interval_s=settings.poll_interval_s,
            now=clock.now,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
            live=positions,
            metrics=metrics,
            prediction_poller=poller,
        ).run(DURATION)
    result = export.export_run(
        mongo_db,
        RUN_ID,
        tmp_path / "export",
        gtfs_dir=gtfs_dir,
        now=clock.now,
    )
    metrics_text = _metrics_text(reader)
    provider.shutdown()

    # The token went where it must: the login query string.
    logins = [
        r for r in olho_vivo.requests if r.url.path.endswith(api.LOGIN_PATH)
    ]
    assert logins
    assert all(r.url.params["token"] == TOKEN for r in logins)
    # The run went through the error paths that log.
    log_text = caplog.text
    for expected in (
        "login answered false",
        "timeout",
        "session rejected (401)",
        "invalid JSON",
        "network error",
        "HTTP 503",
        "token=***",
    ):
        assert expected in log_text, expected
    assert result.gtfs_missing is None
    assert all(result.counts.values()), result.counts

    places = {
        "logs": log_text
        + "\n".join(repr(record.__dict__) for record in caplog.records),
        "metrics": metrics_text,
        "mongo": _mongo_text(mongo_db),
        "redis": _redis_text(redis_client, redis_prefix),
        "export": _export_text(result.directory),
        "repr of settings and client": repr(settings)
        + str(settings)
        + client_repr,
    }
    assert places["metrics"] and places["mongo"] and places["redis"]
    leaks = {
        place: found
        for place, text in places.items()
        if (found := _leaks(TOKEN, text))
    }
    assert leaks == {}


def test_leak_search_finds_every_variant():
    token = secrets.token_hex(32)
    url = httpx.URL(api.BASE_URL + api.LOGIN_PATH, params={"token": token})

    assert "token" in _leaks(token, str(url))
    assert _leaks(token, f"x{token[:16]}y") == ["first 16 chars"]
    assert _leaks(token, token.upper()) == ["upper case"]
    encoded = base64.b64encode(token.encode()).decode()
    assert _leaks(token, encoded) == ["base64"]
    assert _leaks(token, "token=***") == []


def test_no_fixture_holds_something_shaped_like_a_token():
    files = [p for p in fake_api.FIXTURES.rglob("*") if p.is_file()]
    assert files

    shaped = [
        str(path.relative_to(fake_api.FIXTURES))
        for path in files
        if TOKEN_SHAPE.search(path.read_bytes())
    ]

    assert shaped == []
