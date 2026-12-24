"""Intent: Install the problem+json error format on an application."""

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.requests import HTTPConnection, Request
from starlette.responses import Response

from cerberus.errors import CerberusError
from cerberus.platform.http.errors import (
    HttpMethodNotAllowedError,
    HttpNotFoundError,
    HttpStatusError,
    RequestInvalidError,
)
from cerberus.platform.http.middleware import RequestContextMiddleware
from cerberus.platform.http.openapi import document_problems
from cerberus.platform.http.responses import problem_response
from cerberus.platform.http.validation import field_details

HTTP_ERRORS: dict[int, type[CerberusError]] = {
    404: HttpNotFoundError,
    405: HttpMethodNotAllowedError,
}


async def _on_cerberus_error(connection: HTTPConnection, exc: Exception) -> Response:
    """Answer a CerberusError with its status, code, message, and details.

    Functional: A WebSocket error passes on unchanged.
    Technical: Starlette calls this for every subclass of CerberusError.
    Errors: CerberusError (the connection is a WebSocket).
    """
    if not isinstance(exc, CerberusError) or not isinstance(connection, Request):
        raise exc
    return problem_response(connection.scope, exc)


async def _on_http_exception(request: Request, exc: HTTPException) -> Response:
    """Answer an HTTPException with a fixed code.

    Functional: Keeps the status and headers; drops the free text `detail`.
    Technical: A status below 400 is not an error, so it gets no body.
    """
    if exc.status_code < 400:
        return Response(status_code=exc.status_code, headers=exc.headers)
    error = HTTP_ERRORS.get(exc.status_code, HttpStatusError)()
    return problem_response(
        request.scope, error, status=exc.status_code, headers=exc.headers, cause=exc
    )


async def _on_validation_error(request: Request, exc: RequestValidationError) -> Response:
    """Answer a bad request with the location and type of each bad field.

    Functional: Status 422; the response never repeats an input value.
    Technical: Builds flat details from the pydantic errors.
    """
    error = RequestInvalidError(details=field_details(exc.errors()))
    return problem_response(request.scope, error)


def install_error_format(app: FastAPI) -> None:
    """Make every error of an app a problem+json response with a request id.

    Functional: Covers Cerberus, HTTP, validation, and unexpected errors, plus OpenAPI.
    Technical: Three exception handlers and one ASGI middleware; call before the first request.
    """
    app.add_exception_handler(CerberusError, _on_cerberus_error)
    app.add_exception_handler(HTTPException, _on_http_exception)  # ty: ignore[invalid-argument-type]
    app.add_exception_handler(RequestValidationError, _on_validation_error)  # ty: ignore[invalid-argument-type]
    app.add_middleware(RequestContextMiddleware)
    document_problems(app)
