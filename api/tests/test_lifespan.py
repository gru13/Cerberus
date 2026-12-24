"""Intent: Test the lifecycle steps of the API process."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from cerberus.cli import app
from cerberus.errors import ConfigInvalidError
from cerberus.main import create_app


def test_start_and_stop_lines(capsys: pytest.CaptureFixture[str]) -> None:
    with TestClient(create_app()):
        pass

    start, stop = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert (start["event"], stop["event"]) == ("api.start", "api.stop")
    assert (start["predicate"], stop["predicate"]) == ("starts", "stops")
    assert start["subject"] == {"type": "Service", "id": "api"}
    assert start["trace_id"] == stop["trace_id"]


def test_app_without_server_writes_nothing(tmp_path: Path) -> None:
    TestClient(create_app()).get("/api/v1/hello")

    assert not (tmp_path / "data").exists()


def test_bad_config_stops_start(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CERBERUS_MODE", "cloud")

    with pytest.raises(ConfigInvalidError), TestClient(create_app()):
        pass

    assert "CERBERUS_MODE: Use local or hosted." in capsys.readouterr().err


def test_api_command_runs_uvicorn_without_its_log_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr("uvicorn.run", lambda *args, **kwargs: calls.append(kwargs))

    result = CliRunner().invoke(app, ["api"])

    assert result.exit_code == 0
    assert calls[0]["log_config"] is None
    assert calls[0]["access_log"] is False


def test_api_command_stops_on_unwritable_data_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("uvicorn.run", lambda *args, **kwargs: pytest.fail("uvicorn starts"))
    (tmp_path / "data").write_text("a file, not a directory", encoding="utf-8")

    result = CliRunner().invoke(app, ["api"])

    assert result.exit_code == 1
    assert "The logger cannot write the log file." in result.stderr
    assert "Traceback" not in result.output
