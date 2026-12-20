"""Settings read from the environment and the .env file.

Values come from environment variables first and from ``.env`` in the
current directory second. Variable names are case insensitive.

The collector and the gold have separate classes, so that neither asks for
what only the other needs.

Variables of the collector (``Settings``):
    SPTRANS_TOKEN: access token for the Olho Vivo API. Required. Kept as a
        secret, so it never shows in repr, str or logs.
    POLL_INTERVAL_S: seconds between calls to ``/Posicao``. Default 10.
    MONGO_URI: MongoDB connection string. Default ``mongodb://localhost:27017``.
    REDIS_URL: Redis connection URL. Default ``redis://localhost:6379/0``.
    PREDICTION_ROUTES: routes (``lt-tl``, e.g. ``8000-10``) whose arrival
        predictions are collected, separated by commas:
        ``PREDICTION_ROUTES=8000-10,875A-10``. Empty (the default) turns
        prediction collection off.
    STOPPED_AFTER_S: seconds without a position change after which a vehicle
        counts as stopped. Default 300.
    OTEL_EXPORTER_OTLP_ENDPOINT: base OTLP/HTTP endpoint of the
        OpenTelemetry Collector, e.g. ``http://localhost:4318``. Same name
        and meaning as the standard OTel variable. Empty (the default)
        turns metrics off.

Variables of the gold (``GoldSettings``):
    GCP_PROJECT: id of the Google Cloud project with the BigQuery sandbox.
        Required.
    LOAD_MAX_GB: largest estimated size, in GB of 10^9 bytes, that
        ``peabiru load`` sends. Default 3.
"""

from typing import Annotated, Any

import pydantic
import pydantic_settings


class Settings(pydantic_settings.BaseSettings):
    """Collector settings. See the module docstring for each variable."""

    model_config = pydantic_settings.SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    sptrans_token: pydantic.SecretStr
    poll_interval_s: pydantic.PositiveInt = 10
    mongo_uri: str = "mongodb://localhost:27017"
    redis_url: str = "redis://localhost:6379/0"
    prediction_routes: Annotated[list[str], pydantic_settings.NoDecode] = []
    stopped_after_s: pydantic.PositiveInt = 300
    otel_exporter_otlp_endpoint: str | None = None

    @pydantic.field_validator("prediction_routes", mode="before")
    @classmethod
    def _split_routes(cls, value: Any) -> Any:
        """Turns ``"a, b"`` into ``["a", "b"]``, dropping empty items."""
        if isinstance(value, str):
            return [
                route.strip() for route in value.split(",") if route.strip()
            ]
        return value


class GoldSettings(pydantic_settings.BaseSettings):
    """Gold settings. See the module docstring for each variable."""

    model_config = pydantic_settings.SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # The .env also has the token of the API, which must not be in errors.
        hide_input_in_errors=True,
    )

    gcp_project: Annotated[str, pydantic.Field(min_length=1)]
    load_max_gb: pydantic.PositiveFloat = 3
