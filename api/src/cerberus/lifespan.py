"""Intent: Run the lifecycle steps of the API process."""

import sys
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from cerberus.config import load_settings
from cerberus.errors import CerberusError
from cerberus.platform.logging import (
    EntityRef,
    LogContext,
    configure_logging,
    log_context,
    log_event,
    new_trace_id,
)

SERVICE_NAME = "api"


def _log_lifecycle(event: str, msg: str, predicate: str, trace_id: str) -> None:
    """Log one start or stop event of the API process.

    Functional: The subject and the object are the API service.
    Technical: Binds the given trace id only for this line.
    """
    service = EntityRef(type="Service", id=SERVICE_NAME)
    with log_context(LogContext(trace_id=trace_id)):
        log_event(
            level="info",
            event=event,
            msg=msg,
            subject=service,
            predicate=predicate,
            object_=service,
        )


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
    """Set up settings and logs, then log the start and the stop of the API.

    Functional: A bad config stops the start and prints the bad variables to stderr.
    Technical: ASGI lifespan; the start and stop lines share one trace id.
    Errors: ConfigInvalidError, LoggingSetupError.
    """
    try:
        configure_logging(load_settings(), service=SERVICE_NAME)
    except CerberusError as error:
        # Why: plain `uvicorn` prints only the message; the operator needs the details.
        print(error.to_text(), file=sys.stderr)
        raise
    trace_id = new_trace_id()
    _log_lifecycle("api.start", "The API starts.", "starts", trace_id)
    try:
        yield
    finally:
        _log_lifecycle("api.stop", "The API stops.", "stops", trace_id)
