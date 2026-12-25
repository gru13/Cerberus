"""Intent: Give the health tests their shared stubs."""

import socket
import socketserver
import threading
from collections.abc import Generator
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from cerberus.platform.health import service

CHECKS = ("database", "docker", "disk", "data_dir")
ALL_PASS = dict.fromkeys(CHECKS, "pass")


async def passes(_: object) -> bool:
    return True


def stub(monkeypatch: pytest.MonkeyPatch, *names: str) -> None:
    for name in names:
        monkeypatch.setattr(service, f"check_{name}", passes)


def closed_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def assert_only_fails(client: TestClient, *failed: str) -> None:
    response = client.get("/readyz")

    assert response.status_code == 503
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert (body["code"], body["title"]) == ("health.not_ready", "The API is not ready.")
    assert body["details"] == ALL_PASS | dict.fromkeys(failed, "fail")


class PingHandler(socketserver.StreamRequestHandler):
    status = b"200 OK"
    requests: tuple[bytes, ...] = ()

    def handle(self) -> None:
        type(self).requests += (self.rfile.readline(),)
        while self.rfile.readline() not in (b"\r\n", b""):
            pass
        self.wfile.write(b"HTTP/1.1 " + self.status + b"\r\nContent-Length: 2\r\n\r\nOK")


@contextmanager
def serve(server: socketserver.BaseServer) -> Generator[None]:
    thread = threading.Thread(target=server.serve_forever, args=(0.05,))
    thread.start()
    try:
        yield
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
