"""Tests for the settings read from the environment and the .env file."""

import pathlib

import pytest
import typer.testing

from peabiru import cli
from peabiru import config

FAKE_TOKEN = "fake-token-0123456789abcdef"
ENV_VARS = (
    "SPTRANS_TOKEN",
    "POLL_INTERVAL_S",
    "MONGO_URI",
    "REDIS_URL",
    "PREDICTION_ROUTES",
    "STOPPED_AFTER_S",
)


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch, tmp_path):
    """Keeps the real .env and the shell environment out of the tests."""
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)


def _write_env(tmp_path: pathlib.Path, text: str) -> pathlib.Path:
    path = tmp_path / "test.env"
    path.write_text(text)
    return path


def test_defaults(monkeypatch):
    monkeypatch.setenv("SPTRANS_TOKEN", FAKE_TOKEN)

    settings = config.Settings(_env_file=None)

    assert settings.poll_interval_s == 15
    assert settings.mongo_uri == "mongodb://localhost:27017"
    assert settings.redis_url == "redis://localhost:6379/0"
    assert settings.prediction_routes == []
    assert settings.stopped_after_s == 300


def test_reads_all_values_from_env_file(tmp_path):
    env_file = _write_env(
        tmp_path,
        f"SPTRANS_TOKEN={FAKE_TOKEN}\n"
        "POLL_INTERVAL_S=30\n"
        "MONGO_URI=mongodb://mongo:27017\n"
        "REDIS_URL=redis://redis:6379/1\n"
        "PREDICTION_ROUTES=8000-10, 875A-10\n"
        "STOPPED_AFTER_S=600\n",
    )

    settings = config.Settings(_env_file=env_file)

    assert settings.sptrans_token.get_secret_value() == FAKE_TOKEN
    assert settings.poll_interval_s == 30
    assert settings.mongo_uri == "mongodb://mongo:27017"
    assert settings.redis_url == "redis://redis:6379/1"
    assert settings.prediction_routes == ["8000-10", "875A-10"]
    assert settings.stopped_after_s == 600


def test_reads_token_with_space_before_equals(tmp_path):
    env_file = _write_env(tmp_path, f"SPTRANS_TOKEN ={FAKE_TOKEN}\n")

    settings = config.Settings(_env_file=env_file)

    assert settings.sptrans_token.get_secret_value() == FAKE_TOKEN


def test_environment_overrides_env_file(monkeypatch, tmp_path):
    env_file = _write_env(
        tmp_path, f"SPTRANS_TOKEN={FAKE_TOKEN}\nPOLL_INTERVAL_S=30\n"
    )
    monkeypatch.setenv("POLL_INTERVAL_S", "20")

    settings = config.Settings(_env_file=env_file)

    assert settings.poll_interval_s == 20


def test_empty_prediction_routes_is_empty_list(monkeypatch):
    monkeypatch.setenv("SPTRANS_TOKEN", FAKE_TOKEN)
    monkeypatch.setenv("PREDICTION_ROUTES", "")

    settings = config.Settings(_env_file=None)

    assert settings.prediction_routes == []


def test_missing_token_fails():
    with pytest.raises(ValueError, match="sptrans_token"):
        config.Settings(_env_file=None)


@pytest.mark.parametrize("value", ["0", "-5"])
def test_rejects_non_positive_interval(monkeypatch, value):
    monkeypatch.setenv("SPTRANS_TOKEN", FAKE_TOKEN)
    monkeypatch.setenv("POLL_INTERVAL_S", value)

    with pytest.raises(ValueError, match="poll_interval_s"):
        config.Settings(_env_file=None)


def test_token_hidden_from_repr_and_str(monkeypatch):
    monkeypatch.setenv("SPTRANS_TOKEN", FAKE_TOKEN)

    settings = config.Settings(_env_file=None)

    assert FAKE_TOKEN not in repr(settings)
    assert FAKE_TOKEN not in str(settings)
    assert FAKE_TOKEN not in repr(settings.sptrans_token)


def test_cli_help_lists_subcommands():
    result = typer.testing.CliRunner().invoke(cli.app, ["--help"])

    assert result.exit_code == 0
    for command in ("collect", "near", "export", "rebuild-bronze"):
        assert command in result.output


def test_cli_stub_exits_with_message():
    result = typer.testing.CliRunner().invoke(cli.app, ["rebuild-bronze", "x"])

    assert result.exit_code == 1
    assert "not implemented" in result.output


def test_cli_near_accepts_negative_coordinates():
    result = typer.testing.CliRunner().invoke(
        cli.app, ["near", "-23.5505", "-46.6333", "500"]
    )

    assert result.exit_code == 1
    assert "not implemented" in result.output
