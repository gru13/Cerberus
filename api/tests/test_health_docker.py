"""Intent: Test the Docker readiness check against fake Docker servers."""

import shutil
import socketserver
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from cerberus.main import create_app
from cerberus.platform.health import checks
from test_health_support import ALL_PASS, PingHandler, assert_only_fails, serve, stub


@pytest.fixture
def socket_dir() -> Iterator[Path]:
    # Why: a unix socket path has a limit of about 100 bytes; tmp_path can be longer.
    path = Path(tempfile.mkdtemp(prefix="cb-"))
    yield path
    shutil.rmtree(path)


@pytest.fixture
def docker_socket(socket_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[type[PingHandler]]:
    handler = type("Handler", (PingHandler,), {})
    path = socket_dir / "docker.sock"
    monkeypatch.setenv("CERBERUS_DOCKER_HOST", f"unix://{path}")
    with serve(socketserver.ThreadingUnixStreamServer(str(path), handler)):
        yield handler


def test_ready_with_real_database_and_socket(
    migrated_database: str, docker_socket: type[PingHandler], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(checks, "FREE_BYTES_MIN", 0)

    with TestClient(create_app()) as client:
        response = client.get("/readyz")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": ALL_PASS}
    assert response.headers["cache-control"] == "no-store"
    assert docker_socket.requests == (b"GET /_ping HTTP/1.1\r\n",)


def test_docker_non_200_fails(
    docker_socket: type[PingHandler], monkeypatch: pytest.MonkeyPatch
) -> None:
    docker_socket.status = b"500 Server Error"
    stub(monkeypatch, "database", "disk", "data_dir")

    with TestClient(create_app()) as client:
        assert_only_fails(client, "docker")


def test_docker_missing_socket_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CERBERUS_DOCKER_HOST", "unix:///nowhere/docker.sock")
    stub(monkeypatch, "database", "disk", "data_dir")

    with TestClient(create_app()) as client:
        assert_only_fails(client, "docker")


@pytest.mark.parametrize("reply", [b"", b"nonsense\r\n", b"x" * 5000])
def test_docker_bad_reply_fails(reply: bytes, monkeypatch: pytest.MonkeyPatch) -> None:
    class Handler(socketserver.BaseRequestHandler):
        def handle(self) -> None:
            self.request.recv(1024)
            self.request.sendall(reply)

    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
    monkeypatch.setenv("CERBERUS_DOCKER_HOST", f"tcp://127.0.0.1:{server.server_address[1]}")
    stub(monkeypatch, "database", "disk", "data_dir")

    with serve(server), TestClient(create_app()) as client:
        assert_only_fails(client, "docker")


def test_docker_tcp_host_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), PingHandler)
    monkeypatch.setenv("CERBERUS_DOCKER_HOST", f"tcp://127.0.0.1:{server.server_address[1]}")
    stub(monkeypatch, "database", "disk", "data_dir")

    with serve(server), TestClient(create_app()) as client:
        assert client.get("/readyz").status_code == 200
