"""Intent: Give Cerberus code the typed API that writes log events."""

import logging
from collections.abc import Generator
from contextlib import contextmanager

import structlog
from pydantic import BaseModel, ConfigDict

from cerberus.config import LogLevel
from cerberus.platform.logging.models import EntityRef
from cerberus.platform.logging.render import new_trace_id, render_line

EVENT_LOGGER_NAME = "cerberus.events"
# Why: this record attribute marks a line that is already rendered and redacted.
RENDERED_MARK = "cerberus_line"


class LogContext(BaseModel):
    """Optional fields that every log line in one context carries."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    trace_id: str | None = None
    run_id: str | None = None
    user_id: str | None = None
    org_id: str | None = None
    project_version: str | None = None
    issue_version: str | None = None


def bind_trace_id(trace_id: str | None = None) -> str:
    """Bind a trace id to the current context and return it.

    Functional: Uses the given id, or makes a new one when it is absent or empty.
    Technical: Stores the id in structlog context variables (per thread and async task).
    """
    bound = trace_id or new_trace_id()
    structlog.contextvars.bind_contextvars(trace_id=bound)
    return bound


@contextmanager
def log_context(context: LogContext) -> Generator[str]:
    """Bind context fields for the duration of a block, and give the trace id.

    Functional: Restores the old context at the end; always has a trace id.
    Technical: Keeps an outer trace id when the new context has none.
    """
    fields = context.model_dump(exclude_none=True)
    outer = structlog.contextvars.get_contextvars().get("trace_id")
    fields["trace_id"] = context.trace_id or outer or new_trace_id()
    with structlog.contextvars.bound_contextvars(**fields):
        yield fields["trace_id"]


def log_event(
    *,
    level: LogLevel,
    event: str,
    msg: str,
    subject: EntityRef,
    predicate: str,
    object_: EntityRef,
    detail: str | None = None,
) -> None:
    """Write one structured log event with its triple.

    Functional: `event` is a dotted name; `msg` is one STE100 sentence. `detail` is free
        diagnostic text, such as a traceback.
    Technical: Renders the redacted JSON line, then sends it to the stdlib handlers.
    Limits: The line keeps the last 8000 characters of `detail`.
    """
    logger = logging.getLogger(EVENT_LOGGER_NAME)
    levelno = logging.getLevelNamesMapping()[level.upper()]
    if not logger.isEnabledFor(levelno):
        return
    fields: dict[str, object] = {
        "level": level,
        "event_name": event,
        "subject": subject.model_dump(),
        "predicate": predicate,
        "object": object_.model_dump(),
    }
    if detail is not None:
        fields["detail"] = detail
    logger.log(levelno, render_line(msg, fields), extra={RENDERED_MARK: True})
