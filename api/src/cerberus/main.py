"""Intent: Build the FastAPI application that serves the Cerberus HTTP API."""

from fastapi import APIRouter, FastAPI
from pydantic import BaseModel, ConfigDict

from cerberus import __version__
from cerberus.lifespan import lifespan
from cerberus.platform.health import health_router
from cerberus.platform.http import install_error_format
from cerberus.platform.providers import ModuleProviders
from cerberus.projects.router import router as projects_router

API_PREFIX = "/api/v1"


# ==================== DATA ====================


# :::sch:::out:::
class HelloResponse(BaseModel):
    """Reply of the hello endpoint."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    message: str
    version: str


# ==================== CORE ====================


# :::app:::
def create_app(modules: ModuleProviders | None = None) -> FastAPI:
    """Create the Cerberus API application.

    Functional: Returns an app that answers `GET /api/v1/hello` with a ready message.
        Every error is a problem+json response; every response has `X-Request-ID`.
        `GET /healthz` and `GET /readyz` report the health of the process.
        `modules` gives the providers that other modules own.
    Technical: FastAPI app factory; API routes are under `/api/v1`, health routes are
        at the root.
        The lifespan runs only when a server starts the app.
    """
    app = FastAPI(title="Cerberus API", version=__version__, lifespan=lifespan)
    app.state.modules = modules or ModuleProviders()
    router = APIRouter(prefix=API_PREFIX)

    @router.get("/hello", operation_id="hello")
    def hello() -> HelloResponse:
        """Return a short message that shows the API is running."""
        return HelloResponse(message="The Cerberus API is ready.", version=__version__)

    router.include_router(projects_router)
    app.include_router(router)
    app.include_router(health_router)
    install_error_format(app)
    return app


app = create_app()
