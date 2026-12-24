"""Intent: Turn one error into a problem+json response."""

from collections.abc import Mapping

from starlette.responses import Response
from starlette.types import Scope

from cerberus.errors import CerberusError
from cerberus.platform.http.failure_log import log_failure
from cerberus.platform.http.models import PROBLEM_MEDIA_TYPE, PROBLEM_TYPE_PREFIX, Problem
from cerberus.platform.http.request_id import REQUEST_ID_KEY, choose_request_id


def problem_response(
    scope: Scope,
    error: CerberusError,
    *,
    status: int | None = None,
    headers: Mapping[str, str] | None = None,
    cause: BaseException | None = None,
) -> Response:
    """Build the error response of one request, and log the failure.

    Functional: `status` replaces the status of the error class; `headers` are kept.
    Technical: Reads the request id that the middleware puts in the scope state.
        `cause` gives the traceback when the error class only replaces another exception.
    """
    status = error.http_status if status is None else status
    request_id = scope.get("state", {}).get(REQUEST_ID_KEY) or choose_request_id(None)
    problem = Problem(
        type=f"{PROBLEM_TYPE_PREFIX}{error.code}",
        title=error.message,
        status=status,
        code=error.code,
        request_id=request_id,
        details=error.details,
    )
    log_failure(
        request_id=request_id,
        status=status,
        code=error.code,
        method=scope["method"],
        error=cause or error,
    )
    return Response(
        content=problem.model_dump_json(),
        status_code=status,
        headers=headers,
        media_type=PROBLEM_MEDIA_TYPE,
    )
