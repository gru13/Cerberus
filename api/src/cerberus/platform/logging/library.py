"""Intent: Turn stdlib log records into valid Cerberus log lines."""

import logging
import traceback

from cerberus.platform.logging.events import RENDERED_MARK
from cerberus.platform.logging.render import render_line

LIBRARY_MESSAGE = "A library reports a problem."


def is_wanted(record: logging.LogRecord) -> bool:
    """Keep Cerberus events, plus library records at warning level or above."""
    return hasattr(record, RENDERED_MARK) or record.levelno >= logging.WARNING


class JsonLineFormatter(logging.Formatter):
    """Format every record as one JSON line.

    Functional: Cerberus events pass as they are; library records become `library.log`.
    Technical: The message is fixed; the library text goes in the redacted `detail` field.
    """

    def __init__(self, service: str) -> None:
        """Create the formatter for one process name."""
        super().__init__()
        self._service = service

    def format(self, record: logging.LogRecord) -> str:
        """Return the JSON line for one record.

        Functional: Includes the exception type and traceback when the record has one.
        Technical: A record with bad format arguments keeps its raw message.
        """
        if hasattr(record, RENDERED_MARK):
            return record.getMessage()
        try:
            text = record.getMessage()
        except TypeError, ValueError, KeyError:
            text = str(record.msg)
        fields: dict[str, object] = {
            "level": "error" if record.levelno >= logging.ERROR else "warning",
            "event_name": "library.log",
            "subject": {"type": "Library", "id": record.name},
            "predicate": "reports",
            "object": {"type": "Service", "id": self._service},
        }
        if record.exc_info and record.exc_info[0] is not None:
            fields["exception_type"] = record.exc_info[0].__name__
            text += "\n" + "".join(traceback.format_exception(*record.exc_info))
        if record.stack_info:
            text += "\n" + record.stack_info
        fields["detail"] = text
        return render_line(LIBRARY_MESSAGE, fields)
