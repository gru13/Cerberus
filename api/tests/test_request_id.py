"""Intent: Test the request id of each HTTP request."""

import asyncio
import json

import httpx2
import pytest
from fastapi.testclient import TestClient

from cerberus.main import create_app
from cerberus.platform.logging import EntityRef, log_event


def log_line() -> None:
    ref = EntityRef(type="Service", id="api")
    log_event(
        level="error",
        event="test.step",
        msg="The test step runs.",
        subject=ref,
        predicate="starts",
        object_=ref,
    )


def test_success_has_a_new_id() -> None:
    client = TestClient(create_app())

    first = client.get("/api/v1/hello").headers["x-request-id"]
    second = client.get("/api/v1/hello").headers["x-request-id"]

    assert len(first) == 32
    assert first != second


@pytest.mark.parametrize("request_id", ["abcd1234", "a-b_C-" + "9" * 58])
def test_safe_client_id_stays(request_id: str) -> None:
    client = TestClient(create_app())

    response = client.get("/nope", headers={"X-Request-ID": request_id})

    assert response.headers["x-request-id"] == request_id
    assert response.json()["request_id"] == request_id


@pytest.mark.parametrize(
    "request_id", ["short", "a" * 65, "has space 123", "semi;colon12", "sk-" + "a1" * 12]
)
def test_unsafe_client_id_is_replaced(request_id: str) -> None:
    client = TestClient(create_app())

    response = client.get("/api/v1/hello", headers={"X-Request-ID": request_id})

    assert response.headers["x-request-id"] != request_id
    assert len(response.headers["x-request-id"]) == 32


def test_concurrent_requests_keep_their_ids(capsys: pytest.CaptureFixture[str]) -> None:
    app = create_app()
    arrived: list[int] = []
    both = asyncio.Event()

    @app.get("/wait")
    async def wait() -> None:
        arrived.append(1)
        if len(arrived) == 2:
            both.set()
        await asyncio.wait_for(both.wait(), timeout=5)
        log_line()

    async def run() -> list[str]:
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://test") as client:
            replies = await asyncio.gather(
                client.get("/wait", headers={"X-Request-ID": "request-one"}),
                client.get("/wait", headers={"X-Request-ID": "request-two"}),
            )
        log_line()
        return [reply.headers["x-request-id"] for reply in replies]

    with TestClient(app):
        capsys.readouterr()
        ids = asyncio.run(run())
        lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]

    assert ids == ["request-one", "request-two"]
    assert sorted(line["trace_id"] for line in lines[:2]) == ids
    assert lines[2]["trace_id"] not in ids
