"""Intent: Test that stdlib library records become valid Cerberus lines."""

import json
import logging
import logging.config

import pytest
import uvicorn.config

from cerberus.config import load_settings
from cerberus.platform.logging import configure_logging
from cerberus.platform.logging.library import JsonLineFormatter

REQUIRED = {"ts", "level", "msg", "event", "subject", "predicate", "object", "trace_id"}


def lines_of(text: str) -> list[dict[str, object]]:
    return [json.loads(line) for line in text.splitlines()]


def setup() -> None:
    configure_logging(load_settings(), service="api")


def test_library_exception_is_wrapped(capsys: pytest.CaptureFixture[str]) -> None:
    setup()
    secret = "sk-" + "a1" * 12

    try:
        int(secret)
    except ValueError:
        logging.getLogger("asyncio").exception("Task %s failed", "t1")

    out = capsys.readouterr().out
    [line] = lines_of(out)
    assert set(line) == REQUIRED | {"detail", "exception_type"}
    assert line["event"] == "library.log"
    assert line["msg"] == "A library reports a problem."
    assert line["subject"] == {"type": "Library", "id": "asyncio"}
    assert line["object"] == {"type": "Service", "id": "api"}
    assert line["exception_type"] == "ValueError"
    assert "Task t1 failed" in str(line["detail"])
    assert "Traceback" in str(line["detail"])
    assert secret not in out


def test_library_detail_is_bounded(
    capsys: pytest.CaptureFixture[str],
) -> None:
    setup()

    logging.getLogger("lib").warning("x" * 20000)

    [line] = lines_of(capsys.readouterr().out)
    assert len(str(line["detail"])) == 8000


def test_bad_format_arguments_keep_the_raw_message() -> None:
    record = logging.makeLogRecord({"msg": "%d items", "args": ("many",), "levelno": 30})

    line = json.loads(JsonLineFormatter("api").format(record))

    assert line["detail"] == "%d items"


def test_library_info_is_dropped(capsys: pytest.CaptureFixture[str]) -> None:
    setup()
    noisy = logging.getLogger("noisy")
    noisy.setLevel(logging.DEBUG)

    noisy.info("noise")

    assert capsys.readouterr().out == ""


def test_uvicorn_default_handlers_are_replaced(capsys: pytest.CaptureFixture[str]) -> None:
    logging.config.dictConfig(uvicorn.config.LOGGING_CONFIG)
    setup()

    logging.getLogger("uvicorn.error").info("noise")
    logging.getLogger("uvicorn.error").error("bind failed")

    captured = capsys.readouterr()
    assert [line["detail"] for line in lines_of(captured.out)] == ["bind failed"]
    assert captured.err == ""
