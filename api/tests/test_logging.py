"""Intent: Test the JSON log lines of Cerberus events."""

import json
import logging
import stat
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pytest

from cerberus.config import load_settings
from cerberus.platform.constants import MB
from cerberus.platform.logging import (
    EntityRef,
    LogContext,
    bind_trace_id,
    configure_logging,
    log_context,
    log_event,
)
from cerberus.platform.logging.errors import LoggingSetupError

REQUIRED = {"ts", "level", "msg", "event", "subject", "predicate", "object", "trace_id"}


# :::tst:::hlp:::
def emit(msg: str = "The run starts.", level: str = "info") -> None:
    log_event(
        level=level,  # ty: ignore[invalid-argument-type]
        event="run.start",
        msg=msg,
        subject=EntityRef(type="User", id="u1"),
        predicate="starts",
        object_=EntityRef(type="Run", id="r1"),
    )


def lines_of(text: str) -> list[dict[str, object]]:
    return [json.loads(line) for line in text.splitlines()]


def setup() -> None:
    configure_logging(load_settings(), service="api")


# :::tst:::unit:::
def test_line_goes_to_stdout_and_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    setup()
    emit()

    out = capsys.readouterr().out
    log_dir = tmp_path / "data" / "logs"
    assert (log_dir / "cerberus.jsonl").read_text(encoding="utf-8") == out
    assert stat.S_IMODE(log_dir.stat().st_mode) == 0o700
    [line] = lines_of(out)
    assert set(line) == REQUIRED
    assert line["event"] == "run.start"
    assert line["msg"] == "The run starts."
    assert line["level"] == "info"
    assert line["subject"] == {"type": "User", "id": "u1"}
    assert line["object"] == {"type": "Run", "id": "r1"}
    assert str(line["ts"]).endswith("Z")
    assert line["trace_id"]


def test_context_fields(capsys: pytest.CaptureFixture[str]) -> None:
    setup()
    context = LogContext(run_id="r1", user_id="u1", org_id="o1", issue_version="i1")

    with log_context(context) as trace_id:
        emit()
        with log_context(LogContext(project_version="p1")) as inner:
            emit()
    emit()

    first, second, third = lines_of(capsys.readouterr().out)
    assert inner == trace_id == first["trace_id"] == second["trace_id"]
    assert (first["run_id"], first["org_id"], second["project_version"]) == ("r1", "o1", "p1")
    assert "run_id" not in third
    assert third["trace_id"] != trace_id


def test_bound_trace_id(capsys: pytest.CaptureFixture[str]) -> None:
    setup()

    assert bind_trace_id("t-1") == "t-1"
    emit()

    assert lines_of(capsys.readouterr().out)[0]["trace_id"] == "t-1"


def test_log_level(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("CERBERUS_LOG_LEVEL", "warning")
    setup()

    emit(level="info")
    emit(level="error")

    assert [line["level"] for line in lines_of(capsys.readouterr().out)] == ["error"]


def test_event_is_redacted(capsys: pytest.CaptureFixture[str]) -> None:
    setup()
    secret = "ghp_" + "a1" * 18

    emit(msg=f"The key is {secret}.")

    assert secret not in capsys.readouterr().out


def test_setup_is_idempotent(capsys: pytest.CaptureFixture[str]) -> None:
    setup()
    setup()
    emit()

    assert len(capsys.readouterr().out.splitlines()) == 1


def test_rotation_has_limits() -> None:
    setup()

    [handler] = [h for h in logging.getLogger().handlers if isinstance(h, RotatingFileHandler)]

    assert handler.maxBytes == 10 * MB
    assert handler.backupCount == 5


def test_unwritable_data_dir(tmp_path: Path) -> None:
    (tmp_path / "data").write_text("a file, not a directory", encoding="utf-8")

    with pytest.raises(LoggingSetupError) as caught:
        setup()

    assert caught.value.code == "logging.setup.failed"
    assert "path" in caught.value.details


def test_detail_is_redacted_and_limited(capsys: pytest.CaptureFixture[str]) -> None:
    setup()
    ref = EntityRef(type="Run", id="r1")

    log_event(
        level="error",
        event="run.test",
        msg="The test run fails.",
        subject=ref,
        predicate="tests",
        object_=ref,
        detail="x" * 9000 + " password: hunter2",
    )

    [line] = lines_of(capsys.readouterr().out)
    assert len(str(line["detail"])) == 8000
    assert str(line["detail"]).endswith("password: [redacted]")
