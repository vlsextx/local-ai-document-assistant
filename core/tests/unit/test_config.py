"""Settings and secret masking (ADR-0009, docs/security/threat-model.md)."""

import logging
from pathlib import Path

import pytest
from pydantic import ValidationError

from docassist import cli
from docassist.config import Settings

FAKE_KEY = "sk-fake-0123456789abcdef"
URL_VAR = "DOCASSIST_LLAMA_URL"
KEY_VAR = "DOCASSIST_LLAMA_API_KEY"


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> pytest.MonkeyPatch:
    """Neither the environment nor a `.env` of the test machine leaks in."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(URL_VAR, raising=False)
    monkeypatch.delenv(KEY_VAR, raising=False)
    return monkeypatch


def load() -> Settings:
    return Settings()


def with_key(env: pytest.MonkeyPatch) -> Settings:
    env.setenv(KEY_VAR, FAKE_KEY)
    return load()


# Loading


def test_defaults_to_the_local_llama_server_without_a_key(env: pytest.MonkeyPatch) -> None:
    settings = load()

    assert str(settings.llama_url) == "http://127.0.0.1:9931/"
    assert settings.llama_api_key is None


def test_reads_the_environment(env: pytest.MonkeyPatch) -> None:
    env.setenv(URL_VAR, "http://127.0.0.1:9000")

    settings = with_key(env)

    assert str(settings.llama_url) == "http://127.0.0.1:9000/"
    assert settings.llama_api_key is not None
    assert settings.llama_api_key.get_secret_value() == FAKE_KEY


def test_reads_an_env_file(env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(f"{KEY_VAR}={FAKE_KEY}\n", encoding="utf-8")  # in the cwd

    settings = load()

    assert settings.llama_api_key is not None
    assert settings.llama_api_key.get_secret_value() == FAKE_KEY


def test_rejects_a_url_that_is_not_http(env: pytest.MonkeyPatch) -> None:
    env.setenv(URL_VAR, "ftp://127.0.0.1/models")

    with pytest.raises(ValidationError):
        load()


# The key never shows up


def test_key_is_not_in_repr_or_str(env: pytest.MonkeyPatch) -> None:
    settings = with_key(env)

    assert FAKE_KEY not in repr(settings)
    assert FAKE_KEY not in str(settings)


def test_key_is_not_in_dumps(env: pytest.MonkeyPatch) -> None:
    settings = with_key(env)

    assert FAKE_KEY not in settings.model_dump_json()
    assert FAKE_KEY not in str(settings.model_dump())


def test_key_is_not_in_logs(env: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    settings = with_key(env)

    with caplog.at_level(logging.INFO):
        logging.getLogger("docassist.test").info("settings: %s", settings)

    assert FAKE_KEY not in caplog.text


def test_key_pasted_into_another_setting_is_not_in_the_error(env: pytest.MonkeyPatch) -> None:
    env.setenv(URL_VAR, FAKE_KEY)

    with pytest.raises(ValidationError) as excinfo:
        load()

    assert FAKE_KEY not in str(excinfo.value)


# The command line checks the settings at start


def test_cli_stops_on_invalid_settings_without_showing_them(
    env: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    env.setenv(URL_VAR, FAKE_KEY)
    started: list[object] = []

    def fake_run(*args: object, **kwargs: object) -> None:
        started.append(args)

    env.setattr(cli.uvicorn, "run", fake_run)

    with pytest.raises(SystemExit) as excinfo:
        cli.main([])

    error = capsys.readouterr().err
    assert excinfo.value.code == 2
    assert "llama_url" in error
    assert FAKE_KEY not in error
    assert started == []
