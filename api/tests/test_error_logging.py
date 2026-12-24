"""Intent: Test the log event of a failed request."""

import json

import pytest
from fastapi.testclient import TestClient

from sample_routes import SECRET, make_app, make_client


def logged(capsys: pytest.CaptureFixture[str], path: str) -> list[dict[str, object]]:
    client = make_client()
    with client:
        capsys.readouterr()
        client.get(path, headers={"X-Request-ID": "trace-12345"})
        out = capsys.readouterr().out
    return [json.loads(line) for line in out.splitlines() if '"api.stop"' not in line]


def test_crash_logs_one_error_with_redacted_traceback(capsys: pytest.CaptureFixture[str]) -> None:
    [line] = logged(capsys, "/crash?q=query-text")

    assert (line["event"], line["level"], line["trace_id"]) == (
        "request.fail",
        "error",
        "trace-12345",
    )
    assert line["subject"] == {"type": "Request", "id": "trace-12345"}
    assert line["predicate"] == "fails"
    detail = str(line["detail"])
    assert "Traceback" in detail
    assert "ZeroDivisionError: boom password: [redacted]" in detail
    assert detail.endswith("status=500 code=internal.error method=GET")
    assert "hunter2" not in detail
    assert SECRET not in detail
    assert "query-text" not in json.dumps(line)


def test_crash_log_hides_validation_input(capsys: pytest.CaptureFixture[str]) -> None:
    [line] = logged(capsys, "/bad-output")

    assert "ResponseValidationError" in str(line["detail"])
    assert "full user code" not in json.dumps(line)


@pytest.mark.parametrize(("path", "level"), [("/nope?q=query-text", "info"), ("/server", "error")])
def test_failure_logs_one_event(capsys: pytest.CaptureFixture[str], path: str, level: str) -> None:
    [line] = logged(capsys, path)

    assert (line["event"], line["level"]) == ("request.fail", level)
    assert "query-text" not in json.dumps(line)


def test_crash_does_not_reach_the_server() -> None:
    assert TestClient(make_app()).get("/crash").status_code == 500
