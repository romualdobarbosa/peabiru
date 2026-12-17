"""Tests for the Olho Vivo API client, against httpx.MockTransport."""

from collections.abc import Callable
import json
import logging
import pathlib

import httpx
import pydantic
import pytest

from peabiru import config
from peabiru.collector import api

FAKE_TOKEN = "fake-token-0123456789abcdef"
SESSION_COOKIE = "apiCredentials"
FIXTURE = (
    pathlib.Path(__file__).parent.parent / "fixtures" / "posicao_sintetico.json"
)

Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture
def positions_body() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


class FakeApi:
    """Scripted Olho Vivo API.

    Each endpoint pops its next response from a queue; when the queue runs
    dry, it falls back to the happy path. Every request is recorded.
    """

    def __init__(self, positions_body: dict) -> None:
        self.positions_body = positions_body
        self.requests: list[httpx.Request] = []
        self.login_script: list[Handler] = []
        self.positions_script: list[Handler] = []
        self.session = 0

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
        return httpx.Response(200, json=self.positions_body)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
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
        else:
            return httpx.Response(404)
        return handler(request)

    def count(self, path_suffix: str) -> int:
        return sum(1 for r in self.requests if r.url.path.endswith(path_suffix))


def respond(status: int, **kwargs) -> Handler:
    return lambda request: httpx.Response(status, **kwargs)


def time_out(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("timed out", request=request)


def connect_error(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError(f"cannot reach {request.url}", request=request)


@pytest.fixture
def fake_api(positions_body) -> FakeApi:
    return FakeApi(positions_body)


@pytest.fixture
def sleeps() -> list[float]:
    return []


@pytest.fixture
def make_client(fake_api, sleeps):
    clients: list[api.OlhoVivoClient] = []

    def factory(**kwargs) -> api.OlhoVivoClient:
        kwargs.setdefault("retry_policy", api.RetryPolicy())
        client = api.OlhoVivoClient(
            pydantic.SecretStr(FAKE_TOKEN),
            transport=httpx.MockTransport(fake_api),
            sleep=sleeps.append,
            **kwargs,
        )
        clients.append(client)
        return client

    yield factory
    for client in clients:
        client.close()


def test_logs_in_and_returns_the_snapshot(make_client, fake_api, sleeps):
    client = make_client()

    snapshot = client.get_positions()

    assert snapshot == fake_api.positions_body
    assert fake_api.count("/Login/Autenticar") == 1
    login = fake_api.requests[0]
    assert str(login.url).startswith(api.BASE_URL)
    assert login.url.params["token"] == FAKE_TOKEN
    assert sleeps == []


def test_reuses_the_session_cookie_across_calls(make_client, fake_api):
    client = make_client()

    client.get_positions()
    client.get_positions()

    assert fake_api.count("/Login/Autenticar") == 1
    assert fake_api.count("/Posicao") == 2


def test_login_false_is_retried_with_exponential_backoff(
    make_client, fake_api, sleeps
):
    fake_api.login_script = [respond(200, json=False)] * 2
    policy = api.RetryPolicy(base_delay_s=1.0, max_delay_s=60.0)
    client = make_client(retry_policy=policy)

    assert client.get_positions() == fake_api.positions_body

    assert fake_api.count("/Login/Autenticar") == 3
    assert sleeps == [1.0, 2.0]


def test_login_false_every_time_raises_authentication_error(
    make_client, fake_api, sleeps
):
    fake_api.login_script = [respond(200, json=False)] * 10
    client = make_client(retry_policy=api.RetryPolicy(max_attempts=4))

    with pytest.raises(api.AuthenticationError):
        client.get_positions()

    assert fake_api.count("/Login/Autenticar") == 4
    assert fake_api.count("/Posicao") == 0
    assert len(sleeps) == 3


def test_401_mid_session_logs_in_again(make_client, fake_api, sleeps):
    client = make_client()
    client.get_positions()

    fake_api.positions_script = [respond(401, json={"Message": "expired"})]
    assert client.get_positions() == fake_api.positions_body

    assert fake_api.count("/Login/Autenticar") == 2
    assert fake_api.count("/Posicao") == 3
    last = fake_api.requests[-1]
    assert last.headers["cookie"] == f"{SESSION_COOKIE}=s2"
    assert len(sleeps) == 1


def test_401_every_time_raises_authentication_error(make_client, fake_api):
    fake_api.positions_script = [respond(401)] * 10
    client = make_client(retry_policy=api.RetryPolicy(max_attempts=3))

    with pytest.raises(api.AuthenticationError):
        client.get_positions()

    assert fake_api.count("/Posicao") == 3
    assert fake_api.count("/Login/Autenticar") == 3


@pytest.mark.parametrize("status", [429, 500, 502, 503])
def test_transient_status_is_retried(make_client, fake_api, sleeps, status):
    fake_api.positions_script = [respond(status)] * 2
    client = make_client()

    assert client.get_positions() == fake_api.positions_body

    assert fake_api.count("/Posicao") == 3
    assert fake_api.count("/Login/Autenticar") == 1
    assert sleeps == [1.0, 2.0]


def test_transient_status_on_login_is_retried(make_client, fake_api, sleeps):
    fake_api.login_script = [respond(503)]
    client = make_client()

    assert client.get_positions() == fake_api.positions_body
    assert fake_api.count("/Login/Autenticar") == 2


def test_timeout_is_retried(make_client, fake_api, sleeps):
    fake_api.positions_script = [time_out]
    client = make_client()

    assert client.get_positions() == fake_api.positions_body
    assert fake_api.count("/Posicao") == 2
    assert sleeps == [1.0]


def test_timeout_every_time_raises_api_unavailable(
    make_client, fake_api, sleeps
):
    fake_api.positions_script = [time_out] * 10
    client = make_client(retry_policy=api.RetryPolicy(max_attempts=5))

    with pytest.raises(api.ApiUnavailableError):
        client.get_positions()

    assert fake_api.count("/Posicao") == 5
    assert sleeps == [1.0, 2.0, 4.0, 8.0]


def test_backoff_is_capped(make_client, fake_api, sleeps):
    fake_api.positions_script = [respond(500)] * 10
    policy = api.RetryPolicy(max_attempts=6, base_delay_s=2.0, max_delay_s=10.0)
    client = make_client(retry_policy=policy)

    with pytest.raises(api.ApiUnavailableError):
        client.get_positions()

    assert sleeps == [2.0, 4.0, 8.0, 10.0, 10.0]


def test_broken_json_raises_invalid_response(make_client, fake_api, sleeps):
    fake_api.positions_script = [respond(200, content=b'{"hr": "14:3')]
    client = make_client()

    with pytest.raises(api.InvalidResponseError):
        client.get_positions()

    assert fake_api.count("/Posicao") == 1
    assert sleeps == []


def test_json_that_is_not_an_object_raises_invalid_response(
    make_client, fake_api
):
    fake_api.positions_script = [respond(200, json=[1, 2])]
    client = make_client()

    with pytest.raises(api.InvalidResponseError):
        client.get_positions()


def test_unexpected_client_error_is_not_retried(make_client, fake_api, sleeps):
    fake_api.positions_script = [respond(404)]
    client = make_client()

    with pytest.raises(api.InvalidResponseError):
        client.get_positions()

    assert fake_api.count("/Posicao") == 1
    assert sleeps == []


def test_errors_share_a_base_class():
    for error in (
        api.AuthenticationError,
        api.ApiUnavailableError,
        api.InvalidResponseError,
    ):
        assert issubclass(error, api.OlhoVivoError)


def test_uses_the_configured_timeout(make_client, fake_api):
    client = make_client(timeout_s=7.5)
    client.get_positions()

    timeouts = fake_api.requests[-1].extensions["timeout"]
    assert set(timeouts.values()) == {7.5}


@pytest.mark.parametrize(
    "login_script",
    [
        [connect_error] * 10,
        [time_out] * 10,
        [respond(500)] * 10,
        [respond(200, json=False)] * 10,
        [respond(403)],
        [respond(200, content=b"not json")],
    ],
    ids=["connect", "timeout", "5xx", "false", "403", "broken"],
)
def test_token_never_leaks_in_errors_or_logs(
    make_client, fake_api, caplog, login_script
):
    fake_api.login_script = list(login_script)
    client = make_client(retry_policy=api.RetryPolicy(max_attempts=3))
    caplog.set_level(logging.DEBUG)

    with pytest.raises(api.OlhoVivoError) as excinfo:
        client.get_positions()

    error = excinfo.value
    chain = [error, error.__cause__, error.__context__]
    assert all(
        FAKE_TOKEN not in str(e) and FAKE_TOKEN not in repr(e) for e in chain
    )
    assert FAKE_TOKEN not in excinfo.getrepr(chain=True).__str__()
    assert FAKE_TOKEN not in caplog.text
    assert FAKE_TOKEN not in repr(client)


def test_token_never_leaks_in_logs_on_success(make_client, caplog):
    caplog.set_level(logging.DEBUG)
    client = make_client()

    client.get_positions()

    assert "HTTP Request" in caplog.text
    assert FAKE_TOKEN not in caplog.text


def test_from_settings_reads_the_token(fake_api, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SPTRANS_TOKEN", FAKE_TOKEN)
    with api.OlhoVivoClient.from_settings(
        config.Settings(), transport=httpx.MockTransport(fake_api)
    ) as client:
        assert client.get_positions() == fake_api.positions_body
