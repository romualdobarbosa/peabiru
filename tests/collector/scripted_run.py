"""A short scripted collection run, shared by the rebuild and export tests.

``collect`` runs the real collector (``loop.Collector`` plus the prediction
``Poller``) against ``fake_api`` on a ``FakeClock``, writing raw and bronze
into a test database, as ``peabiru collect`` does.
"""

from collections.abc import Sequence
import datetime as dt
from typing import Any

import httpx
import pydantic
import pymongo.database

from collector import fake_api
from peabiru.collector import api
from peabiru.collector import loop
from peabiru.collector import predictions

FAKE_TOKEN = "fake-token-0123456789abcdef"
RUN_ID = "2026-12-17"
INTERVAL_S = 15
# 14:32:40 in São Paulo, as in test_loop: two polls per hr.
START = dt.datetime(2026, 12, 17, 17, 32, 40, tzinfo=dt.UTC)
REQUEST_S = 0.25


class ScriptedPositions:
    """``AdvancingPositions`` with per-``hr`` edits, to put every case in raw.

    - 14:32: one vehicle with a bad latitude (a schema failure).
    - 14:33: one extra vehicle that repeats a 14:32 reading (same vehicle and
      ``ta``) somewhere else: a conflict, the first value must win.
    - 14:34: ``hr`` is not ``HH:MM``, so raw keeps it and bronze gets
      nothing from it.
    """

    def __init__(
        self, clock: fake_api.FakeClock, *, refresh_s: int = 60
    ) -> None:
        self.advancing = fake_api.AdvancingPositions(clock, refresh_s=refresh_s)
        self.first_reading: dict[str, Any] | None = None

    def __call__(self) -> fake_api.Body:
        body = self.advancing()
        hr = body["hr"]
        if hr == "14:32":
            body["l"][1]["vs"][0]["py"] = "north"
            self.first_reading = dict(body["l"][0]["vs"][0])
        elif hr == "14:33":
            assert self.first_reading is not None
            moved = {**self.first_reading, "px": -46.6}
            body["l"][0]["vs"].append(moved)
        elif hr == "14:34":
            body["hr"] = "14h34"
        return body


def collect(  # noqa: PLR0913 (all but one are keyword-only)
    db: pymongo.database.Database,
    *,
    run_id: str = RUN_ID,
    duration: dt.timedelta = dt.timedelta(minutes=2),
    start: dt.datetime = START,
    prediction_routes: Sequence[str] = (fake_api.PREDICTIONS_ROUTE,),
    refresh_s: int = 60,
) -> None:
    """Runs a simulated collection into ``db``, as ``peabiru collect`` does.

    By default predictions of both directions of ``875A-10`` are collected
    too: a round at the start and one a minute later. Only direction 2 gets
    stops in the answer. Pass empty ``prediction_routes`` for a run without
    predictions. ``refresh_s`` is how often positions change; below 60 one
    ``hr`` gets several snapshots.
    """
    clock = fake_api.FakeClock(start)
    olho_vivo = fake_api.FakeApi(
        ScriptedPositions(clock, refresh_s=refresh_s),
        fake_api.AdvancingPredictions(clock),
    )
    olho_vivo.on_request = lambda request: clock.advance(REQUEST_S)
    with api.OlhoVivoClient(
        pydantic.SecretStr(FAKE_TOKEN),
        transport=httpx.MockTransport(olho_vivo),
        sleep=clock.sleep,
    ) as client:
        poller = predictions.Poller(
            client,
            predictions.MongoSink(db),
            routes=prediction_routes,
            collection_run_id=run_id,
            now=clock.now,
            monotonic=clock.monotonic,
        )
        loop.Collector(
            client,
            loop.MongoSink(db),
            collection_run_id=run_id,
            interval_s=INTERVAL_S,
            now=clock.now,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
            prediction_poller=poller,
        ).run(duration)
