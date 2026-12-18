"""Tests for the live positions in Redis and the ``peabiru near`` command."""

import datetime as dt
import logging
from typing import Any

import httpx
import pydantic
import pytest
import redis
import typer.testing

from collector import fake_api
from peabiru import cli
from peabiru.collector import api
from peabiru.collector import live
from peabiru.collector import loop
from peabiru.collector import models

T0 = dt.datetime(2026, 12, 17, 17, 0, 0, tzinfo=dt.UTC)
STOPPED_AFTER_S = 300
# Praça da Sé.
SE_LAT, SE_LON = -23.5505, -46.6333
FAKE_TOKEN = "fake-token-0123456789abcdef"
# Same start as test_loop: a 1 min run sees two distinct contents.
LOOP_START = dt.datetime(2026, 12, 17, 17, 32, 40, tzinfo=dt.UTC)


def _reading(
    vehicle_id: str,
    *,
    at: dt.datetime,
    lat: float = SE_LAT,
    lon: float = SE_LON,
    route: str = "8000-10",
) -> models.Reading:
    return models.Reading(
        vehicle_id=vehicle_id,
        route=route,
        route_code=33435,
        direction=1,
        accessible=True,
        captured_at=at,
        location=models.Point(coordinates=(lon, lat)),
        lineage=models.Lineage(
            collection_run_id="test",
            snapshot_id="test:1",
            snapshot_hr="14:00",
            received_at=at,
        ),
    )


def _after(seconds: float) -> dt.datetime:
    return T0 + dt.timedelta(seconds=seconds)


# Pure helpers.


def test_distance_between_two_points_in_meters():
    # 0.001 degree of latitude is about 111 m.
    assert live.distance_m(
        SE_LAT, SE_LON, SE_LAT + 0.001, SE_LON
    ) == pytest.approx(111.2, abs=0.5)
    assert live.distance_m(SE_LAT, SE_LON, SE_LAT, SE_LON) == 0


def test_latest_reading_per_vehicle_wins():
    old = _reading("1", at=T0)
    new = _reading("1", at=_after(10), lat=SE_LAT + 0.01)
    other = _reading("2", at=T0)

    latest = live.latest_per_vehicle([new, old, other])

    assert latest == {"1": new, "2": other}


# Against a real Redis.


@pytest.fixture
def positions(redis_client, redis_prefix) -> live.LivePositions:
    return live.LivePositions(
        redis_client, prefix=redis_prefix, stopped_after_s=STOPPED_AFTER_S
    )


@pytest.mark.integration
def test_near_lists_vehicle_route_and_distance(positions):
    positions.update(
        [
            _reading("near", at=T0, route="8000-10"),
            # About 111 m north.
            _reading("close", at=T0, lat=SE_LAT + 0.001, route="875A-10"),
            # About 11 km north.
            _reading("far", at=T0, lat=SE_LAT + 0.1),
        ],
        now=T0,
    )

    found = positions.near(SE_LAT, SE_LON, 500)

    assert [(v.vehicle_id, v.route) for v in found] == [
        ("near", "8000-10"),
        ("close", "875A-10"),
    ]
    assert found[0].distance_m == pytest.approx(0, abs=1)
    assert found[1].distance_m == pytest.approx(111.2, abs=1)


@pytest.mark.integration
def test_geo_set_keeps_only_the_latest_position(positions):
    positions.update([_reading("1", at=T0)], now=T0)
    positions.update([_reading("1", at=_after(15), lat=SE_LAT + 0.1)], now=T0)

    assert positions.near(SE_LAT, SE_LON, 500) == []
    assert [
        v.vehicle_id for v in positions.near(SE_LAT + 0.1, SE_LON, 500)
    ] == ["1"]


@pytest.mark.integration
def test_same_coordinate_does_not_advance_last_move(positions):
    positions.update([_reading("1", at=T0)], now=T0)
    positions.update([_reading("1", at=_after(200))], now=_after(200))
    positions.update([_reading("1", at=_after(400))], now=_after(400))

    state = positions.vehicle("1")

    assert state is not None
    assert state.moved_at == T0
    assert state.seen_at == _after(400)


@pytest.mark.integration
def test_gps_jitter_below_the_threshold_is_not_a_move(positions):
    positions.update([_reading("1", at=T0)], now=T0)
    # About 3 m away.
    positions.update(
        [_reading("1", at=_after(15), lat=SE_LAT + 0.00003)], now=_after(15)
    )

    assert positions.vehicle("1").moved_at == T0


@pytest.mark.integration
def test_a_real_move_advances_last_move(positions):
    positions.update([_reading("1", at=T0)], now=T0)
    positions.update(
        [_reading("1", at=_after(15), lat=SE_LAT + 0.001)], now=_after(15)
    )

    assert positions.vehicle("1").moved_at == _after(15)


@pytest.mark.integration
def test_slow_drift_counts_once_it_adds_up(positions):
    # 4.4 m per reading: no single step is a move, but the sum is.
    for step in range(4):
        positions.update(
            [_reading("1", at=_after(15 * step), lat=SE_LAT + 0.00004 * step)],
            now=_after(15 * step),
        )

    assert positions.vehicle("1").moved_at == _after(45)


@pytest.mark.integration
def test_older_reading_than_stored_is_ignored(positions):
    positions.update([_reading("1", at=_after(60))], now=_after(60))
    result = positions.update(
        [_reading("1", at=T0, lat=SE_LAT + 0.1)], now=_after(60)
    )

    assert result.updated == 0
    assert positions.vehicle("1").seen_at == _after(60)
    assert [v.vehicle_id for v in positions.near(SE_LAT, SE_LON, 100)] == ["1"]


@pytest.mark.integration
def test_counts_active_and_stopped(positions):
    # "parked" never moves, "moving" moves every reading, "gone" stops
    # showing up after the first reading.
    positions.update(
        [
            _reading("parked", at=T0),
            _reading("moving", at=T0),
            _reading("gone", at=T0),
        ],
        now=T0,
    )
    for step in range(1, 25):
        at = _after(15 * step)
        positions.update(
            [
                _reading("parked", at=at),
                _reading("moving", at=at, lat=SE_LAT + 0.001 * step),
            ],
            now=at,
        )

    # 360 s after T0: "parked" has not moved for more than 300 s and "gone"
    # was last seen more than ACTIVE_WITHIN_S ago.
    counts = positions.counts(now=_after(360))

    assert counts == live.VehicleCounts(active=2, stopped=1)


@pytest.mark.integration
def test_stopped_needs_more_than_stopped_after_s(positions):
    positions.update([_reading("1", at=T0)], now=T0)
    positions.update(
        [_reading("1", at=_after(STOPPED_AFTER_S))], now=_after(STOPPED_AFTER_S)
    )

    exactly = positions.counts(now=_after(STOPPED_AFTER_S))
    after = positions.counts(now=_after(STOPPED_AFTER_S + 1))

    assert exactly == live.VehicleCounts(active=1, stopped=0)
    assert after == live.VehicleCounts(active=1, stopped=1)


@pytest.mark.integration
def test_vehicle_not_seen_for_a_while_is_dropped(positions):
    positions.update([_reading("gone", at=T0)], now=T0)
    later = _after(live.ACTIVE_WITHIN_S + 15)

    result = positions.update([_reading("here", at=later)], now=later)

    assert result.dropped == 1
    assert positions.vehicle("gone") is None
    assert [v.vehicle_id for v in positions.near(SE_LAT, SE_LON, 100)] == [
        "here"
    ]
    assert positions.counts(now=later) == live.VehicleCounts(
        active=1, stopped=0
    )


@pytest.mark.integration
def test_counts_of_an_empty_store(positions):
    assert positions.counts(now=T0) == live.VehicleCounts(active=0, stopped=0)
    assert positions.near(SE_LAT, SE_LON, 1000) == []


# Plugged into the collection loop.


class _MemorySink:
    def prepare(self) -> None:
        pass

    def last_content_hash(self, collection_run_id: str) -> str | None:
        return None

    def save(self, body, readings, *, collection_run_id, received_at):
        return loop.SaveResult(
            raw_inserted=True,
            readings=loop.store.UpsertResult(
                inserted=len(readings), unchanged=0, conflicts=[]
            ),
        )


class _RecordingLive:
    def __init__(self, failures: list[Exception] | None = None) -> None:
        self.calls: list[tuple[list[models.Reading], dt.datetime]] = []
        self.failures = failures or []

    def update(self, readings, *, now):
        if self.failures:
            raise self.failures.pop(0)
        self.calls.append((list(readings), now))
        return live.UpdateResult(updated=len(readings), moved=0, dropped=0)


@pytest.fixture
def make_collector():
    clock = fake_api.FakeClock(LOOP_START)
    olho_vivo = fake_api.FakeApi(fake_api.AdvancingPositions(clock))
    clients: list[api.OlhoVivoClient] = []

    def factory(live_positions) -> loop.Collector:
        client = api.OlhoVivoClient(
            pydantic.SecretStr(FAKE_TOKEN),
            transport=httpx.MockTransport(olho_vivo),
            sleep=clock.sleep,
        )
        clients.append(client)
        return loop.Collector(
            client,
            _MemorySink(),
            collection_run_id="test",
            interval_s=15,
            now=clock.now,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
            live=live_positions,
        )

    yield factory
    for client in clients:
        client.close()


def test_each_new_content_updates_the_live_positions(make_collector):
    recorder = _RecordingLive()
    collector = make_collector(recorder)

    collector.run(dt.timedelta(minutes=1))

    # Four polls, two distinct contents: only those reach Redis.
    assert len(recorder.calls) == 2
    readings, now = recorder.calls[0]
    assert len(readings) == 50
    # The reception time of the body, from the wall clock.
    assert now >= LOOP_START


def test_redis_down_does_not_stop_the_loop(make_collector, caplog):
    recorder = _RecordingLive(
        failures=[redis.ConnectionError("Connection refused")]
    )
    collector = make_collector(recorder)

    with caplog.at_level(logging.ERROR):
        first = collector.run_cycle()

    assert first.stored == 1
    assert recorder.calls == []
    assert "ConnectionError" in caplog.text


# The command line.


def test_near_accepts_negative_coordinates(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SPTRANS_TOKEN", FAKE_TOKEN)
    monkeypatch.setenv("REDIS_URL", "redis://example:6379/3")
    seen: dict[str, Any] = {}

    def fake_near(redis_url, lat, lon, radius_m):
        seen.update(url=redis_url, lat=lat, lon=lon, radius_m=radius_m)
        return [
            live.NearbyVehicle("11433", "8000-10", 12.4),
            live.NearbyVehicle("22001", "875A-10", 480.0),
        ]

    monkeypatch.setattr(live, "find_near", fake_near)

    result = typer.testing.CliRunner().invoke(
        cli.app, ["near", "-23.5505", "-46.6333", "500"]
    )

    assert result.exit_code == 0, result.output
    assert seen == {
        "url": "redis://example:6379/3",
        "lat": -23.5505,
        "lon": -46.6333,
        "radius_m": 500.0,
    }
    lines = result.output.splitlines()
    assert lines[0].split() == ["vehicle", "route", "distance_m"]
    assert lines[1].split() == ["11433", "8000-10", "12"]
    assert lines[2].split() == ["22001", "875A-10", "480"]


def test_near_with_nothing_around(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SPTRANS_TOKEN", FAKE_TOKEN)
    monkeypatch.setattr(live, "find_near", lambda *args: [])

    result = typer.testing.CliRunner().invoke(
        cli.app, ["near", "-23.5505", "-46.6333", "500"]
    )

    assert result.exit_code == 0, result.output
    assert "No vehicles within 500 m" in result.output


def test_near_reports_redis_down(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SPTRANS_TOKEN", FAKE_TOKEN)

    def refuse(*args):
        raise redis.ConnectionError("Connection refused")

    monkeypatch.setattr(live, "find_near", refuse)

    result = typer.testing.CliRunner().invoke(
        cli.app, ["near", "-23.5505", "-46.6333", "500"]
    )

    assert result.exit_code == 1
    assert "Redis" in result.output


@pytest.mark.integration
def test_near_command_against_real_redis(
    monkeypatch, tmp_path, redis_client, redis_prefix
):
    positions = live.LivePositions(
        redis_client, prefix=redis_prefix, stopped_after_s=STOPPED_AFTER_S
    )
    positions.update([_reading("11433", at=T0)], now=T0)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SPTRANS_TOKEN", FAKE_TOKEN)
    monkeypatch.setattr(live, "DEFAULT_PREFIX", redis_prefix)

    result = typer.testing.CliRunner().invoke(
        cli.app, ["near", "-23.5505", "-46.6333", "500"]
    )

    assert result.exit_code == 0, result.output
    assert result.output.splitlines()[1].split() == ["11433", "8000-10", "0"]
