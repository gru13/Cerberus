"""Intent: Run the lifecycle steps of the API process."""

import sys
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncEngine

from cerberus.config import Settings, load_settings
from cerberus.errors import CerberusError
from cerberus.platform.db.engine import create_database_engine, create_session_factory
from cerberus.platform.logging import (
    EntityRef,
    LogContext,
    configure_logging,
    log_context,
    log_event,
    new_trace_id,
)
from cerberus.platform.providers import build_providers

SERVICE_NAME = "api"


# ==================== DATA ====================


# :::sch:::ctx:::
# shared between requests
class AppResources(BaseModel):
    """The objects that one running API shares between its requests."""

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)

    settings: Settings
    engine: AsyncEngine


# ==================== HELPERS ====================


# :::hlp:::
def app_resources(app: FastAPI) -> AppResources:
    """Return the shared objects that the lifespan puts on the application."""
    return app.state.resources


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


# ==================== CORE ====================


# :::app:::
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Set up settings, logs, the database engine, and the providers of the API.

    Functional: A bad config or hosted mode stops the start and prints the reason to stderr.
        The API starts when the database is down; it does not migrate.
    Technical: ASGI lifespan; the start and stop lines share one trace id.
        The engine connects on first use and closes its pool at the stop.
    Errors: ConfigInvalidError, LoggingSetupError, HostedModeError.
    """
    try:
        settings = load_settings()
        configure_logging(settings, service=SERVICE_NAME)
    except CerberusError as error:
        # Why: plain `uvicorn` prints only the message; the operator needs the details.
        print(error.to_text(), file=sys.stderr)
        raise
    engine = create_database_engine(settings)
    app.state.resources = AppResources(settings=settings, engine=engine)
    app.state.session_factory = create_session_factory(engine)
    try:
        app.state.providers = build_providers(
            settings, app.state.session_factory, app.state.modules
        )
    except CerberusError as error:
        print(error.to_text(), file=sys.stderr)
        await engine.dispose()
        raise
    trace_id = new_trace_id()
    _log_lifecycle("api.start", "The API starts.", "starts", trace_id)
    try:
        yield
    finally:
        await engine.dispose()
        _log_lifecycle("api.stop", "The API stops.", "stops", trace_id)
