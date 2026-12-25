"""Intent: Log one failed HTTP request."""

import traceback

from fastapi.exceptions import ValidationException
from pydantic import ValidationError
from sqlalchemy.exc import StatementError

from cerberus.lifespan import SERVICE_NAME
from cerberus.platform.logging import EntityRef, log_event

CHAIN_LINKS_MAX = 10


def _traceback_text(error: BaseException) -> str:
    """Return the traceback of an error as safe diagnostic text.

    Functional: A validation or SQL error gives only its type and frames, not its message.
    Technical: Follows the cause and context links to find such an error.
    Limits: 10 links.
    Why: These messages repeat input or row values, which can be a full user file.
    """
    link: BaseException | None = error
    for _ in range(CHAIN_LINKS_MAX):
        if link is None:
            return "".join(traceback.format_exception(error))
        if isinstance(link, ValidationError | ValidationException | StatementError):
            break
        link = link.__cause__ or link.__context__
    frames = "".join(traceback.format_tb(error.__traceback__))
    return f"{frames}{type(error).__name__}"


def log_failure(
    *, request_id: str, status: int, code: str, method: str, error: BaseException | None
) -> None:
    """Write the one `request.fail` event of a failed request.

    Functional: Status 500 and above is an `error` event with the traceback; less is `info`.
    Technical: The status and code end the `detail` text, because a long text keeps its end.
        The path, query, body, and headers stay out of the log.
    """
    detail = f"status={status} code={code} method={method}"
    if status >= 500 and error is not None:
        detail = f"{_traceback_text(error)}\n{detail}"
    log_event(
        level="error" if status >= 500 else "info",
        event="request.fail",
        msg="The request fails.",
        subject=EntityRef(type="Request", id=request_id),
        predicate="fails",
        object_=EntityRef(type="Service", id=SERVICE_NAME),
        detail=detail,
    )
