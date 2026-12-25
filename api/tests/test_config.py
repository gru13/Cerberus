"""Intent: Test that settings load safely from the environment."""

import traceback
from pathlib import Path

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from cerberus.cli import app
from cerberus.config import load_settings
from cerberus.errors import ConfigInvalidError

PASSWORD = "hunter2" + "-very-private"


def test_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CERBERUS_DATA_DIR")

    settings = load_settings()

    assert settings.mode == "local"
    assert settings.log_level == "info"
    assert settings.docker_host == "unix:///var/run/docker.sock"
    assert settings.data_dir == tmp_path / "home" / ".cerberus"
    url = settings.database_url.get_secret_value()
    assert url == "postgresql://cerberus@127.0.0.1:5432/cerberus"


def test_environment_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CERBERUS_MODE", "hosted")
    monkeypatch.setenv("CERBERUS_LOG_LEVEL", "debug")
    monkeypatch.setenv("CERBERUS_DATABASE_URL", f"postgresql+psycopg://u:{PASSWORD}@db/c")
    monkeypatch.setenv("CERBERUS_UNKNOWN", "x")

    settings = load_settings()

    assert (settings.mode, settings.log_level) == ("hosted", "debug")
    assert PASSWORD not in repr(settings)
    assert PASSWORD not in str(settings.model_dump())


def test_settings_are_frozen() -> None:
    settings = load_settings()

    with pytest.raises(ValidationError):
        settings.mode = "hosted"  # ty: ignore[invalid-assignment]


def test_dotenv_file_is_not_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".env").write_text("CERBERUS_MODE=hosted\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    assert load_settings().mode == "local"


def test_error_names_every_bad_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CERBERUS_MODE", "cloud")
    monkeypatch.setenv("CERBERUS_DATABASE_URL", "mysql://db")
    monkeypatch.setenv("CERBERUS_DATA_DIR", "relative/dir")
    monkeypatch.setenv("CERBERUS_LOG_LEVEL", "loud")

    with pytest.raises(ConfigInvalidError) as caught:
        load_settings()

    assert caught.value.code == "config.invalid"
    assert set(caught.value.details) == {
        "CERBERUS_MODE",
        "CERBERUS_DATABASE_URL",
        "CERBERUS_DATA_DIR",
        "CERBERUS_LOG_LEVEL",
    }
    assert "cloud" not in caught.value.to_text()


@pytest.mark.parametrize(
    "url",
    [
        f"mysql://user:{PASSWORD}@db/c",
        f"postgresql://user:{PASSWORD}@db:notaport/c",
        f"postgresql://user:{PASSWORD}#x@db/c",
        f"postgresql://user:{PASSWORD}@[db/c",
        f"postgresql:{PASSWORD}",
        PASSWORD,
    ],
)
def test_bad_database_url_never_leaks(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CERBERUS_DATABASE_URL", url)

    with pytest.raises(ConfigInvalidError) as caught:
        load_settings()

    error = caught.value
    printed = "".join(traceback.format_exception(error))
    for text in (str(error), repr(error), str(error.details), error.to_text(), printed):
        assert PASSWORD not in text
    assert error.__cause__ is None
    assert error.__context__ is None


def test_api_command_stops_on_bad_config(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[object] = []
    monkeypatch.setattr("uvicorn.run", lambda *args, **kwargs: started.append(args))
    monkeypatch.setenv("CERBERUS_DATABASE_URL", f"mysql://user:{PASSWORD}@db/c")

    result = CliRunner().invoke(app, ["api"])

    assert result.exit_code == 1
    assert "The configuration is not valid." in result.stderr
    assert "CERBERUS_DATABASE_URL: Use a postgresql URL." in result.stderr
    assert "Traceback" not in result.output
    assert PASSWORD not in result.output
    assert started == []


def test_doctor_reports_bad_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CERBERUS_MODE", "cloud")

    result = CliRunner().invoke(app, ["doctor"])

    assert result.exit_code == 1
    assert "FAIL The configuration is not valid." in result.output
    assert "CERBERUS_MODE" in result.output


def test_doctor_reports_good_config(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["doctor"])

    assert "PASS The configuration is valid." in result.output
    assert not (tmp_path / "data").exists()


@pytest.mark.parametrize(
    "host",
    ["unix:///run/user/1000/docker.sock", "tcp://docker:2375", "tcp://[::1]:2375"],
)
def test_good_docker_host(host: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CERBERUS_DOCKER_HOST", host)

    assert load_settings().docker_host == host


@pytest.mark.parametrize(
    "host",
    [
        f"http://{PASSWORD}:2375",
        f"tcp://user:{PASSWORD}@docker:2375",
        f"tcp://{PASSWORD}",
        f"tcp://{PASSWORD}:0",
        f"tcp://{PASSWORD}:99999",
        f"tcp://{PASSWORD}:2375/path",
        f"tcp://[{PASSWORD}:2375",
        f"unix://{PASSWORD}/docker.sock",
        f"unix:///{PASSWORD}?x=1",
        f"unix:{PASSWORD}",
        f"/{PASSWORD}",
        "unix:///",
        "",
    ],
)
def test_bad_docker_host_never_leaks(host: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CERBERUS_DOCKER_HOST", host)

    with pytest.raises(ConfigInvalidError) as caught:
        load_settings()

    error = caught.value
    assert error.details == {"CERBERUS_DOCKER_HOST": "Use unix:///path or tcp://host:port."}
    assert PASSWORD not in "".join(traceback.format_exception(error))
