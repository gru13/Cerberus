"""Intent: Test the request middleware on raw ASGI cases."""

import asyncio
import json

import pytest
from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

from cerberus.main import create_app
from cerberus.platform.http.middleware import RequestContextMiddleware


def test_websocket_passes_through() -> None:
    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)

    @app.websocket("/ws")
    async def echo(socket: WebSocket) -> None:
        await socket.accept()
        await socket.send_text(str("request_id" in socket.scope.get("state", {})))
        await socket.close()

    with TestClient(app).websocket_connect("/ws") as socket:
        assert socket.receive_text() == "False"


def test_error_after_response_start_is_only_logged(capsys: pytest.CaptureFixture[str]) -> None:
    async def broken(_scope: Scope, _receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200})
        raise ZeroDivisionError

    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    async def receive() -> Message:
        return {"type": "http.disconnect"}

    scope: Scope = {"type": "http", "method": "GET", "headers": []}
    with TestClient(create_app()):
        capsys.readouterr()
        asyncio.run(RequestContextMiddleware(broken)(scope, receive, send))
        [line] = capsys.readouterr().out.splitlines()

    assert [message["type"] for message in sent] == ["http.response.start"]
    assert json.loads(line)["event"] == "request.fail"
