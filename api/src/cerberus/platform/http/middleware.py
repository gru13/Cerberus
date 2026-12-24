"""Intent: Guard each HTTP request with its request id.

Why: Pure ASGI, not BaseHTTPMiddleware, so context variables and streams work as usual.
"""

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from cerberus.errors import CerberusError
from cerberus.platform.http.errors import InternalError
from cerberus.platform.http.request_id import REQUEST_ID_HEADER, REQUEST_ID_KEY, choose_request_id
from cerberus.platform.http.responses import problem_response
from cerberus.platform.logging import LogContext, log_context


class RequestContextMiddleware:
    """Give one HTTP request its id, its log context, and its last error boundary.

    Functional: Every response has `X-Request-ID`; an unexpected error gives a 500 problem.
    Technical: Binds the id as `trace_id`; WebSocket and lifespan scopes pass through.
    Why: Starlette sends `Exception` handlers to its outer ServerErrorMiddleware, which raises
        the error again. Then uvicorn logs it a second time. This class catches it first.
    """

    def __init__(self, app: ASGIApp) -> None:
        """Wrap the next ASGI application."""
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Run one request inside its context.

        Functional: An error after the response starts is only logged; the server then
            closes the connection, because the status is already sent.
        Technical: Adds the header on `http.response.start`; the context ends with the request.
        Errors: None; every `Exception` becomes a response or a log line.
        """
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        request_id = choose_request_id(Headers(scope=scope).get(REQUEST_ID_HEADER))
        scope.setdefault("state", {})[REQUEST_ID_KEY] = request_id
        started = False

        async def send_with_id(message: Message) -> None:
            """Add the request id header to the start of the response.

            Functional: Also remembers that the response starts.
            Technical: Replaces a header of the same name, so the response has one id.
            """
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                message.setdefault("headers", [])
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        with log_context(LogContext(trace_id=request_id)):
            try:
                await self._app(scope, receive, send_with_id)
            # Why: this is the request boundary; no error may reach the client as raw text.
            except Exception as exc:  # noqa: BLE001
                error = exc if isinstance(exc, CerberusError) else InternalError()
                response = problem_response(scope, error, cause=exc)
                if not started:
                    await response(scope, receive, send_with_id)
