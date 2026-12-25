"""Intent: Serve the health routes at the root of the API."""

from fastapi import APIRouter, Request, Response

from cerberus.lifespan import app_resources
from cerberus.platform.health.errors import NotReadyError
from cerberus.platform.health.schemas import Live, Ready
from cerberus.platform.health.service import check_readiness
from cerberus.platform.http.responses import problem_response

NO_STORE = {"Cache-Control": "no-store"}

router = APIRouter()


@router.get("/healthz", operation_id="healthz")
async def healthz(response: Response) -> Live:
    """Report that the process runs.

    Functional: Always 200; it does not touch a dependency.
    Technical: Runs on the event loop, so a blocked loop gives no answer.
    """
    response.headers.update(NO_STORE)
    return Live(status="live")


@router.get("/readyz", operation_id="readyz", response_model=Ready)
async def readyz(request: Request, response: Response) -> Ready | Response:
    """Report if the API can do its work.

    Functional: 200 when all checks pass, else 503 `health.not_ready` with each result.
    Technical: Builds the error response here, because the common handler cannot add
        the `Cache-Control` header.
    """
    resources = app_resources(request.app)
    try:
        ready = await check_readiness(resources.settings, resources.engine)
    except NotReadyError as error:
        return problem_response(request.scope, error, headers=NO_STORE)
    response.headers.update(NO_STORE)
    return ready
