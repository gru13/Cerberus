"""Intent: Render the fields of one log event as a redacted JSON line."""

from collections.abc import MutableMapping
from typing import Any
from uuid import uuid4

import structlog

from cerberus.platform.logging.redaction import redact_mapping

DETAIL_CHARS_MAX = 8000

type EventDict = MutableMapping[str, Any]


def new_trace_id() -> str:
    """Return a new random trace id."""
    return uuid4().hex


def _ensure_trace_id(_logger: object, _method: str, event_dict: EventDict) -> EventDict:
    """Add a trace id when the context has none."""
    if not event_dict.get("trace_id"):
        event_dict["trace_id"] = new_trace_id()
    return event_dict


def _redact(_logger: object, _method: str, event_dict: EventDict) -> EventDict:
    """Remove secrets from every field, then put the main fields first.

    Functional: Every line starts with `ts`, `level`, and `msg`.
    Technical: Cleans a copy of the event; a dict keeps its insert order in JSON.
    """
    cleaned = redact_mapping(dict(event_dict))
    first = {key: cleaned[key] for key in ("ts", "level", "msg", "event") if key in cleaned}
    return first | cleaned


def _limit_detail(_logger: object, _method: str, event_dict: EventDict) -> EventDict:
    """Keep the end of a long `detail` text.

    Functional: Bounds the line size; the end of a traceback names the error.
    Technical: Runs after redaction, so a cut cannot expose a part of a secret.
    Limits: 8000 characters.
    """
    if "detail" in event_dict:
        event_dict["detail"] = event_dict["detail"][-DETAIL_CHARS_MAX:]
    return event_dict


_RENDERER = structlog.wrap_logger(
    structlog.ReturnLogger(),
    wrapper_class=structlog.BoundLogger,
    processors=[
        structlog.contextvars.merge_contextvars,
        structlog.processors.TimeStamper(fmt="iso", utc=True, key="ts"),
        # Why: structlog calls its message `event`; our `event` is the dotted name.
        structlog.processors.EventRenamer("msg", replace_by="event_name"),
        _ensure_trace_id,
        _redact,
        _limit_detail,
        structlog.processors.JSONRenderer(),
    ],
)


def render_line(msg: str, fields: dict[str, object]) -> str:
    """Return one JSON log line.

    Functional: Adds time, context, and trace id; removes secrets.
    Technical: Runs the structlog processor chain on a logger that returns the text.
    """
    return str(_RENDERER.msg(msg, **fields))
