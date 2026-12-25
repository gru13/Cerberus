"""Intent: Test the health routes of the API."""

import json
import os
import shutil
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from cerberus.main import create_app
from cerberus.platform.health import checks, service
from test_health_support import CHECKS, assert_only_fails, closed_port, stub

PASSWORD = "hunter2" + "-very-private"


@pytest.fixture
def silent_port() -> Iterator[int]:
    # Why: the kernel accepts the connection into the backlog, and nobody ever answers.
    with socket.create_server(("127.0.0.1", 0)) as server:
        yield server.getsockname()[1]


def test_live_with_everything_down(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CERBERUS_DATABASE_URL", f"postgresql://u@127.0.0.1:{closed_port()}/c")
    monkeypatch.setenv("CERBERUS_DOCKER_HOST", "unix:///nowhere/docker.sock")
    monkeypatch.setattr(checks, "FREE_BYTES_MIN", 2**62)

    with TestClient(create_app()) as client:
        response = client.get("/healthz")

    assert (response.status_code, response.json()) == (200, {"status": "live"})
    assert response.headers["cache-control"] == "no-store"


def test_database_down_hides_password(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    url = f"postgresql://u:{PASSWORD}@127.0.0.1:{closed_port()}/c"
    monkeypatch.setenv("CERBERUS_DATABASE_URL", url)
    stub(monkeypatch, "docker", "disk", "data_dir")

    with TestClient(create_app()) as client:
        assert_only_fails(client, "database")
        text = client.get("/readyz").text

    logs = capsys.readouterr().out
    logs += (tmp_path / "data" / "logs" / "cerberus.jsonl").read_text(encoding="utf-8")
    assert PASSWORD not in text + logs
    assert "127.0.0.1" not in text + logs
    assert "request.fail" in [json.loads(line)["event"] for line in logs.splitlines()]


@pytest.mark.parametrize("name", ["database", "docker"])
def test_silent_dependency_times_out(
    name: str, silent_port: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CERBERUS_DATABASE_URL", f"postgresql://u@127.0.0.1:{silent_port}/c")
    monkeypatch.setenv("CERBERUS_DOCKER_HOST", f"tcp://127.0.0.1:{silent_port}")
    monkeypatch.setattr(service, "CHECK_LIMIT_S", 0.2)
    stub(monkeypatch, *(other for other in CHECKS if other != name))

    with TestClient(create_app()) as client:
        start = time.monotonic()
        assert_only_fails(client, name)
        assert time.monotonic() - start < 1.5


@pytest.mark.parametrize("name", ["disk", "data_dir"])
def test_hung_file_call_times_out(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    release = threading.Event()
    target = "shutil.disk_usage" if name == "disk" else "tempfile.NamedTemporaryFile"
    monkeypatch.setattr(service, "CHECK_LIMIT_S", 0.2)
    stub(monkeypatch, *(other for other in CHECKS if other != name))

    with TestClient(create_app()) as client:
        monkeypatch.setattr(target, lambda *args, **kwargs: release.wait(10))
        try:
            start = time.monotonic()
            assert_only_fails(client, name)
            assert time.monotonic() - start < 1.5
        finally:
            release.set()
            monkeypatch.undo()


def test_low_disk_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(checks, "FREE_BYTES_MIN", 2**62)
    stub(monkeypatch, "database", "docker", "data_dir")

    with TestClient(create_app()) as client:
        assert_only_fails(client, "disk")


def test_data_dir_that_is_a_file_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stub(monkeypatch, "database", "docker", "disk")

    with TestClient(create_app()) as client:
        shutil.rmtree(tmp_path / "data")
        (tmp_path / "data").write_text("a file", encoding="utf-8")
        assert_only_fails(client, "data_dir")


def test_missing_data_dir_fails_and_stays_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub(monkeypatch, "database", "docker")

    with TestClient(create_app()) as client:
        shutil.rmtree(tmp_path / "data")
        assert_only_fails(client, "disk", "data_dir")

    assert not (tmp_path / "data").exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="Root can write to a read-only directory.")
def test_unwritable_data_dir_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(checks, "FREE_BYTES_MIN", 0)
    stub(monkeypatch, "database", "docker")

    with TestClient(create_app()) as client:
        (tmp_path / "data").chmod(0o500)
        try:
            assert_only_fails(client, "data_dir")
        finally:
            (tmp_path / "data").chmod(0o700)


def test_data_dir_check_leaves_no_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(checks, "FREE_BYTES_MIN", 0)
    stub(monkeypatch, "database", "docker")

    with TestClient(create_app()) as client:
        assert client.get("/readyz").status_code == 200

    assert [path.name for path in (tmp_path / "data").iterdir()] == ["logs"]


def test_openapi_has_both_operations() -> None:
    paths = create_app().openapi()["paths"]

    for path, operation_id in (("/healthz", "healthz"), ("/readyz", "readyz")):
        operation = paths[path]["get"]
        assert operation["operationId"] == operation_id
        content = operation["responses"]["default"]["content"]
        assert content["application/problem+json"]["schema"]["$ref"].endswith("/Problem")
    ready = paths["/readyz"]["get"]["responses"]["200"]["content"]["application/json"]
    assert ready["schema"]["$ref"].endswith("/Ready")
