"""Client for the Olho Vivo API (SPTrans): login, session, ``/Posicao``.

Also ``/Previsao/Linha`` (arrival predictions of one route direction).

The API authenticates with ``POST /Login/Autenticar?token=...``, which
answers ``true`` or ``false`` and sets a session cookie. Every later call
rides on that cookie. This client keeps the session, logs in again when the
API answers 401 or the login answers ``false``, and retries 429, 5xx,
timeouts and network errors with exponential backoff. ``/Posicao`` also
answers HTTP 200 with the body ``null`` now and then (9 of 358 polls on
2026-12-18); that is retried too. ``/Previsao/Linha`` does not retry it.

The token travels in the login query string. It never shows up in the
exceptions raised here (they carry the endpoint path only and drop the
httpx cause, whose message may hold the full URL), nor in the ``httpx``
request log, which gets a filter that redacts it.
"""

from collections.abc import Callable
import dataclasses
import enum
import json
import logging
import re
import time
from typing import Any, Self

import httpx
import pydantic

from peabiru import config

BASE_URL = "https://api.olhovivo.sptrans.com.br/v2.1"
LOGIN_PATH = "/Login/Autenticar"
POSITIONS_PATH = "/Posicao"
PREDICTIONS_PATH = "/Previsao/Linha"

# Longest wait for one call. A slow call delays the next poll.
REQUEST_TIMEOUT_S = 10.0

_TRANSIENT_STATUSES = frozenset({429}) | frozenset(range(500, 600))

logger = logging.getLogger(__name__)


class OlhoVivoError(Exception):
    """Base class for every error raised by this client."""


class AuthenticationError(OlhoVivoError):
    """Login answered ``false`` or the API kept answering 401."""


class ApiUnavailableError(OlhoVivoError):
    """429, 5xx, timeout, network or ``null`` errors outlasted every retry.

    ``null`` counts only for ``/Posicao``.
    """


class InvalidResponseError(OlhoVivoError):
    """The API answered something this client cannot use.

    Broken JSON, a body of the wrong shape or an unexpected status (a 4xx
    other than 401 and 429). Not retried: the next poll tries again. A
    ``null`` body is one of these, except in ``/Posicao``, which retries it.
    """


@dataclasses.dataclass(frozen=True)
class RetryPolicy:
    """How many times to try a call and how long to wait between tries.

    The wait before try ``n + 1`` is ``base_delay_s * 2 ** (n - 1)``, capped
    at ``max_delay_s``. With the defaults: 1, 2, 4 and 8 s, about one poll
    interval in total.

    Attributes:
        max_attempts: tries per call, the first one included.
        base_delay_s: wait after the first failed try.
        max_delay_s: longest wait between two tries.
    """

    max_attempts: int = 5
    base_delay_s: float = 1.0
    max_delay_s: float = 60.0

    def delay_s(self, failed_attempts: int) -> float:
        """Returns the wait after ``failed_attempts`` failed tries.

        Args:
            failed_attempts: failed tries so far, at least 1.

        Returns:
            Seconds to wait before the next try.
        """
        return min(
            self.base_delay_s * 2 ** (failed_attempts - 1), self.max_delay_s
        )


class _Failure(enum.Enum):
    AUTH = "auth"
    TRANSIENT = "transient"


class _RetryableError(Exception):
    """A failed try worth repeating. Internal to the retry loop."""

    def __init__(self, kind: _Failure, reason: str) -> None:
        super().__init__(reason)
        self.kind = kind
        self.reason = reason


class _RedactTokenFilter(logging.Filter):
    """Masks ``token=...`` in log records, e.g. httpx's request log."""

    _pattern = re.compile(r"(token=)[^&\s\"']+", re.IGNORECASE)

    def filter(self, record: logging.LogRecord) -> bool:
        """Rewrites the record with the token masked. Never drops it."""
        message = record.getMessage()
        redacted = self._pattern.sub(r"\1***", message)
        if redacted != message:
            record.msg = redacted
            record.args = None
        return True


_REDACT_TOKEN = _RedactTokenFilter()


def _install_log_redaction() -> None:
    httpx_logger = logging.getLogger("httpx")
    if _REDACT_TOKEN not in httpx_logger.filters:
        httpx_logger.addFilter(_REDACT_TOKEN)


class OlhoVivoClient:
    """Synchronous client for the Olho Vivo API.

    Use it as a context manager, or call ``close`` when done.
    """

    def __init__(
        self,
        token: pydantic.SecretStr,
        *,
        timeout_s: float = REQUEST_TIMEOUT_S,
        retry_policy: RetryPolicy | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Builds the client. Nothing is sent until the first call.

        Args:
            token: the API access token.
            timeout_s: timeout of each HTTP call, in seconds.
            retry_policy: tries and backoff for every call.
            transport: httpx transport; tests pass an
                ``httpx.MockTransport``.
            sleep: waits between tries; tests pass a fake to skip the wait.
        """
        _install_log_redaction()
        self._token = token
        self._retry_policy = retry_policy or RetryPolicy()
        self._sleep = sleep
        self._http = httpx.Client(
            base_url=BASE_URL, timeout=timeout_s, transport=transport
        )
        self._logged_in = False

    @classmethod
    def from_settings(
        cls,
        settings: config.Settings,
        **kwargs: Any,
    ) -> Self:
        """Builds a client from the collector settings.

        Args:
            settings: the collector settings, source of the token.
            **kwargs: passed on to the constructor.

        Returns:
            A new client.
        """
        return cls(settings.sptrans_token, **kwargs)

    def __repr__(self) -> str:
        """Shows the base URL and session state, never the token."""
        return (
            f"OlhoVivoClient(base_url={BASE_URL!r},"
            f" logged_in={self._logged_in})"
        )

    def __enter__(self) -> Self:
        """Returns the client itself."""
        return self

    def __exit__(self, *exc_info: object) -> None:
        """Closes the client."""
        self.close()

    def close(self) -> None:
        """Closes the underlying HTTP connections."""
        self._http.close()

    def get_positions(self) -> dict[str, Any]:
        """Fetches the positions of the whole fleet (``GET /Posicao``).

        Logs in first when there is no session, and again whenever the API
        answers 401.

        Returns:
            The response body as parsed JSON, untouched: ``{"hr": ..., "l":
            [...]}``.

        Raises:
            AuthenticationError: login kept failing.
            ApiUnavailableError: 429, 5xx, timeouts, network errors or
                ``null`` bodies outlasted every retry.
            InvalidResponseError: broken JSON, wrong shape or an unexpected
                status.
        """
        return self._with_retry(
            POSITIONS_PATH,
            lambda: self._try_get(POSITIONS_PATH, retry_null=True),
        )

    def get_line_predictions(
        self,
        route_code: int,
        *,
        retry_policy: RetryPolicy | None = None,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        """Fetches the arrival predictions of one route direction.

        ``GET /Previsao/Linha?codigoLinha=<cl>``, on the same session and
        with the same login and error handling as ``get_positions``.

        Args:
            route_code: Internal SPTrans code of the route direction
                (``cl``), not the route sign.
            retry_policy: Overrides the client's policy for this call.
            timeout_s: Overrides the client's timeout for this call. A login
                it needs still uses the client's.

        Returns:
            The response body as parsed JSON, untouched: ``{"hr": ...,
            "ps": [...]}``.

        Raises:
            AuthenticationError: login kept failing.
            ApiUnavailableError: 429, 5xx, timeouts or network errors
                outlasted every retry.
            InvalidResponseError: broken JSON, wrong shape (``null``
                included, never retried here) or an unexpected status.
        """
        return self._with_retry(
            PREDICTIONS_PATH,
            lambda: self._try_get(
                PREDICTIONS_PATH,
                params={"codigoLinha": route_code},
                timeout_s=timeout_s,
            ),
            retry_policy,
        )

    def _with_retry(
        self,
        endpoint: str,
        attempt: Callable[[], dict[str, Any]],
        retry_policy: RetryPolicy | None = None,
    ) -> dict[str, Any]:
        policy = retry_policy or self._retry_policy
        failure: _RetryableError | None = None
        for attempt_number in range(1, policy.max_attempts + 1):
            try:
                return attempt()
            except _RetryableError as error:
                failure = error
            if attempt_number < policy.max_attempts:
                delay_s = policy.delay_s(attempt_number)
                logger.warning(
                    "%s failed (%s), try %d of %d, retrying in %.1f s",
                    endpoint,
                    failure.reason,
                    attempt_number,
                    policy.max_attempts,
                    delay_s,
                )
                self._sleep(delay_s)

        assert failure is not None
        message = (
            f"{endpoint} failed after {policy.max_attempts} tries:"
            f" {failure.reason}"
        )
        logger.error(message)
        if failure.kind is _Failure.AUTH:
            raise AuthenticationError(message)
        raise ApiUnavailableError(message)

    def _try_get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        retry_null: bool = False,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        if not self._logged_in:
            self._login()
        options = {} if timeout_s is None else {"timeout": timeout_s}
        response = self._send("GET", path, params=params, **options)
        if response.status_code == httpx.codes.UNAUTHORIZED:
            self._logged_in = False
            raise _RetryableError(_Failure.AUTH, "session rejected (401)")
        body = _parse_json(path, response)
        if body is None and retry_null:
            raise _RetryableError(_Failure.TRANSIENT, "answered null")
        if not isinstance(body, dict):
            raise InvalidResponseError(
                f"{path} answered {type(body).__name__}, expected a JSON object"
            )
        return body

    def _login(self) -> None:
        self._http.cookies.clear()
        response = self._send(
            "POST",
            LOGIN_PATH,
            params={"token": self._token.get_secret_value()},
        )
        if response.status_code == httpx.codes.UNAUTHORIZED:
            raise _RetryableError(_Failure.AUTH, "login rejected (401)")
        if _parse_json(LOGIN_PATH, response) is not True:
            raise _RetryableError(_Failure.AUTH, "login answered false")
        self._logged_in = True
        logger.info("logged in to the Olho Vivo API")

    def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        """Sends one request, sorting out transient failures.

        Returns the response for 2xx and 401. Raises ``_RetryableError`` for
        429, 5xx, timeouts and network errors, ``InvalidResponseError`` for
        any other status. The httpx error is never chained, since its
        message may hold the URL with the token.
        """
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.TimeoutException as error:
            reason = f"timeout ({type(error).__name__})"
        except httpx.TransportError as error:
            reason = f"network error ({type(error).__name__})"
        else:
            status = response.status_code
            if response.is_success or status == httpx.codes.UNAUTHORIZED:
                return response
            if status in _TRANSIENT_STATUSES:
                raise _RetryableError(_Failure.TRANSIENT, f"HTTP {status}")
            raise InvalidResponseError(f"{path} answered HTTP {status}")
        raise _RetryableError(_Failure.TRANSIENT, reason)


def _parse_json(path: str, response: httpx.Response) -> Any:
    try:
        return json.loads(response.content)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise InvalidResponseError(
            f"{path} answered invalid JSON: {type(error).__name__}"
        ) from None
