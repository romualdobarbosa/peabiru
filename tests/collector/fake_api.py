"""Simulated Olho Vivo API and clock, shared by the collector tests.

``FakeApi`` is an ``httpx.MockTransport`` handler with state: a session
cookie, scripted responses per endpoint and, through ``AdvancingPositions``
and ``AdvancingPredictions``, an ``hr`` that moves with a ``FakeClock``.
Wrap it with ``httpx.MockTransport(fake_api)``.
"""

from collections.abc import Callable
import copy
import datetime as dt
import json
import pathlib
from typing import Any

import httpx

from peabiru.collector import explode

SESSION_COOKIE = "apiCredentials"
FIXTURES = pathlib.Path(__file__).parent.parent / "fixtures"
FIXTURE = FIXTURES / "posicao_2026-12-18.json"
PREDICTIONS_FIXTURE = FIXTURES / "previsao_2026-12-18.json"
FIXTURE_RECEIVED_AT = dt.datetime(
    2026, 12, 18, 14, 40, 45, 638974, tzinfo=dt.UTC
)
"""When the API answered ``fixture_body``."""
PREDICTIONS_RECEIVED_AT = dt.datetime(
    2026, 12, 18, 14, 40, 50, 110104, tzinfo=dt.UTC
)
"""When the API answered ``predictions_fixture_body``."""
PREDICTIONS_ROUTE = "875A-10"
"""Route of the predictions fixture; its vehicles run on this route."""
PREDICTIONS_ROUTE_CODE = 33377
"""``cl`` of the predictions fixture (``875A-10``, direction 2)."""

Handler = Callable[[httpx.Request], httpx.Response]
Body = dict[str, Any]


def fixture_body() -> Body:
    """A real ``/Posicao`` answer, cut down to 11 of its 2041 lines.

    The lines are whole and byte for byte as received, in the original
    order. They were picked for variety: both directions of two routes, a
    one-digit ``tl``, a padded sign, letters in the route, a four-digit
    prefix, vehicles that are not accessible and a ``ta`` 32 minutes old.
    """
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def predictions_fixture_body() -> Body:
    """A real ``/Previsao/Linha`` answer, whole.

    It answers for ``PREDICTIONS_ROUTE_CODE``; its vehicles are the ones of
    that line in ``fixture_body``. Most stops have an empty name and the last
    one has no vehicles.
    """
    return json.loads(PREDICTIONS_FIXTURE.read_text(encoding="utf-8"))


class FakeClock:
    """Simulated time: ``sleep`` advances it, nothing really waits.

    Attributes:
        start: Wall clock time at monotonic zero. Aware.
        elapsed_s: Seconds since ``start``.
        sleeps: Every wait asked for, in order.
    """

    def __init__(self, start: dt.datetime) -> None:
        self.start = start
        self.elapsed_s = 0.0
        self.sleeps: list[float] = []

    def now(self) -> dt.datetime:
        """Current wall clock time, aware."""
        return self.start + dt.timedelta(seconds=self.elapsed_s)

    def monotonic(self) -> float:
        """Seconds since the clock started."""
        return self.elapsed_s

    def sleep(self, seconds: float) -> None:
        """Records the wait and moves time forward."""
        self.sleeps.append(seconds)
        self.advance(seconds)

    def advance(self, seconds: float) -> None:
        """Moves time forward without recording a wait."""
        self.elapsed_s += seconds


class AdvancingPositions:
    """``/Posicao`` bodies whose ``hr`` follows a clock, as the real API.

    ``hr`` is the clock's minute in São Paulo time. Positions change every
    ``refresh_s`` seconds: every ``ta`` is a few seconds before the last
    change. With the default, 60, each new ``hr`` brings new readings and a
    repeated ``hr`` brings the same ones; a divisor of 60 gives several
    contents under one ``hr``, as the real API does.
    """

    def __init__(
        self,
        clock: FakeClock,
        base: Body | None = None,
        *,
        refresh_s: int = 60,
    ) -> None:
        self.clock = clock
        self.refresh_s = refresh_s
        self.base = base if base is not None else fixture_body()

    def __call__(self) -> Body:
        """Builds the body the API would answer now."""
        local = self.clock.now().astimezone(explode.SAO_PAULO)
        minute = local.replace(second=0, microsecond=0)
        refreshed = minute + dt.timedelta(
            seconds=local.second // self.refresh_s * self.refresh_s
        )
        body = copy.deepcopy(self.base)
        body["hr"] = f"{minute:%H:%M}"
        for line in body["l"]:
            for index, vehicle in enumerate(line["vs"]):
                captured = refreshed - dt.timedelta(seconds=index + 1)
                vehicle["ta"] = captured.astimezone(dt.UTC).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                )
        return body


class AdvancingPredictions:
    """``/Previsao/Linha`` bodies whose ``hr`` follows a clock.

    For ``PREDICTIONS_ROUTE_CODE`` it answers the fixture with ``hr`` set to
    the clock's minute, each arrival ``t`` a few minutes after it and each
    ``ta`` a few seconds before it. Any other ``cl`` gets no stops.
    """

    def __init__(self, clock: FakeClock, base: Body | None = None) -> None:
        self.clock = clock
        self.base = base if base is not None else predictions_fixture_body()

    def __call__(self, route_code: int) -> Body:
        """Builds the body the API would answer now for ``route_code``."""
        local = self.clock.now().astimezone(explode.SAO_PAULO)
        minute = local.replace(second=0, microsecond=0)
        if route_code != PREDICTIONS_ROUTE_CODE:
            return {"hr": f"{minute:%H:%M}", "ps": []}
        body = copy.deepcopy(self.base)
        body["hr"] = f"{minute:%H:%M}"
        for stop_index, stop in enumerate(body["ps"]):
            for index, vehicle in enumerate(stop["vs"]):
                arrival = minute + dt.timedelta(minutes=3 * (stop_index + 1))
                vehicle["t"] = f"{arrival:%H:%M}"
                captured = minute - dt.timedelta(seconds=index + 1)
                vehicle["ta"] = captured.astimezone(dt.UTC).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                )
        return body


class FakeApi:
    """Scripted Olho Vivo API.

    Each endpoint pops its next response from a queue; when the queue runs
    dry, it falls back to the happy path. Every request is recorded.

    Attributes:
        positions_body: Body of a successful ``/Posicao``, or a callable that
            builds it on each call (e.g. ``AdvancingPositions``).
        predictions_body: Body of a successful ``/Previsao/Linha``, or a
            callable that builds it from ``codigoLinha`` (e.g.
            ``AdvancingPredictions``). None answers no stops.
        on_request: Called with every request before it is answered; tests
            use it to spend simulated time or to fire a stop signal mid-call.
    """

    def __init__(
        self,
        positions_body: Body | Callable[[], Body],
        predictions_body: Body | Callable[[int], Body] | None = None,
    ) -> None:
        self.positions_body = positions_body
        self.predictions_body = predictions_body
        self.requests: list[httpx.Request] = []
        self.login_script: list[Handler] = []
        self.positions_script: list[Handler] = []
        self.predictions_script: list[Handler] = []
        self.on_request: Callable[[httpx.Request], None] | None = None
        self.session = 0

    def current_body(self) -> Body:
        """The body a successful ``/Posicao`` answers right now."""
        if callable(self.positions_body):
            return self.positions_body()
        return self.positions_body

    def login_ok(self, request: httpx.Request) -> httpx.Response:
        self.session += 1
        return httpx.Response(
            200,
            json=True,
            headers={"set-cookie": f"{SESSION_COOKIE}=s{self.session}; Path=/"},
        )

    def positions_ok(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("cookie") != f"{SESSION_COOKIE}=s{self.session}":
            return httpx.Response(401, json={"Message": "denied"})
        return httpx.Response(200, json=self.current_body())

    def predictions_ok(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("cookie") != f"{SESSION_COOKIE}=s{self.session}":
            return httpx.Response(401, json={"Message": "denied"})
        route_code = int(request.url.params["codigoLinha"])
        if self.predictions_body is None:
            return httpx.Response(200, json={"hr": "00:00", "ps": []})
        if callable(self.predictions_body):
            return httpx.Response(200, json=self.predictions_body(route_code))
        return httpx.Response(200, json=self.predictions_body)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.on_request is not None:
            self.on_request(request)
        if request.url.path.endswith("/Login/Autenticar"):
            assert request.method == "POST"
            handler = (
                self.login_script.pop(0) if self.login_script else self.login_ok
            )
        elif request.url.path.endswith("/Posicao"):
            assert request.method == "GET"
            handler = (
                self.positions_script.pop(0)
                if self.positions_script
                else self.positions_ok
            )
        elif request.url.path.endswith("/Previsao/Linha"):
            assert request.method == "GET"
            handler = (
                self.predictions_script.pop(0)
                if self.predictions_script
                else self.predictions_ok
            )
        else:
            return httpx.Response(404)
        return handler(request)

    def count(self, path_suffix: str) -> int:
        return sum(1 for r in self.requests if r.url.path.endswith(path_suffix))
