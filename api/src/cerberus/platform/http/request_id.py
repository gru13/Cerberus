"""Intent: Choose the id of one HTTP request."""

import re

from cerberus.platform.logging import new_trace_id
from cerberus.platform.logging.redaction import redact_text

REQUEST_ID_HEADER = "X-Request-ID"
REQUEST_ID_KEY = "request_id"
REQUEST_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{8,64}")


def choose_request_id(candidate: str | None) -> str:
    """Return the id that the client sends when it is safe, or a new id.

    Functional: A safe id has 8 to 64 letters, digits, `_`, or `-`.
    Technical: Also rejects an id that the log redaction changes, so logs keep the same id.
    Limits: 64 characters.
    """
    if candidate is None or REQUEST_ID_PATTERN.fullmatch(candidate) is None:
        return new_trace_id()
    if redact_text(candidate) != candidate:
        return new_trace_id()
    return candidate
