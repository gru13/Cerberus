"""Intent: Test the problem+json shape of every error response."""

import json
from collections.abc import Callable

import httpx2
import pytest
from fastapi.testclient import TestClient

from sample_routes import SECRET, make_app, make_client

KEYS = {"type", "title", "status", "code", "request_id", "details"}

REQUESTS: list[tuple[Callable[[TestClient], httpx2.Response], int, str]] = [
    (lambda c: c.get("/nope"), 404, "http.not_found"),
    (lambda c: c.delete("/api/v1/hello"), 405, "http.method_not_allowed"),
    (lambda c: c.get("/http/418"), 418, "http.error"),
    (lambda c: c.get("/http/404"), 404, "http.not_found"),
    (lambda c: c.get("/http/x"), 422, "request.invalid"),
    (lambda c: c.post("/body", content=b"{"), 422, "request.invalid"),
    (lambda c: c.get("/conflict"), 409, "test.conflict"),
    (lambda c: c.get("/server"), 503, "test.server"),
    (lambda c: c.get("/crash"), 500, "internal.error"),
    (lambda c: c.get("/bad-output"), 500, "internal.error"),
]


@pytest.mark.parametrize(("send", "status", "code"), REQUESTS)
def test_every_error_has_one_shape(
    send: Callable[[TestClient], httpx2.Response], status: int, code: str
) -> None:
    response = send(make_client())

    body = response.json()
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    assert set(body) == KEYS
    assert (body["status"], body["code"], body["type"]) == (status, code, f"/problems/{code}")
    assert body["request_id"] == response.headers["x-request-id"]
    assert SECRET not in response.text
    assert "boom" not in response.text


def test_cerberus_error_keeps_message_and_details() -> None:
    body = make_client().get("/conflict").json()

    assert body["title"] == "The sample step fails."
    assert body["details"] == {"run_id": "r1"}


def test_http_error_keeps_headers() -> None:
    client = make_client()

    assert client.get("/http/401").headers["x-extra"] == "1"
    assert client.delete("/api/v1/hello").headers["allow"] == "GET"


def test_status_below_400_has_no_body() -> None:
    response = make_client().get("/http/304")

    assert (response.status_code, response.content) == (304, b"")


def test_validation_details_hide_values() -> None:
    payload = {"count": SECRET, "tags": {"a b " + SECRET: "x"}, SECRET: 1}

    response = make_client().post("/body", json=payload)

    assert response.json()["details"] == {
        "body.name": "missing",
        "body.count": "int_parsing",
        "body.tags.?": "int_parsing",
        "body.[redacted]": "extra_forbidden",
    }
    assert SECRET not in response.text


def test_validation_details_have_a_limit() -> None:
    payload = {"name": "n", "count": 1, "tags": {f"k{i}": "x" for i in range(50)}}

    details = make_client().post("/body", json=payload).json()["details"]

    assert len(details) == 21
    assert details["fields_omitted"] == 30


def test_openapi_shows_one_error_shape() -> None:
    client = TestClient(make_app())

    spec = client.get("/openapi.json").json()

    operations = [op for path in spec["paths"].values() for op in path.values()]
    for operation in operations:
        assert "422" not in operation["responses"]
        content = operation["responses"]["default"]["content"]
        assert content == {
            "application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}}
        }
    schemas = spec["components"]["schemas"]
    assert set(schemas["Problem"]["required"]) == KEYS
    assert "HTTPValidationError" not in schemas
    assert "HTTPValidationError" not in json.dumps(spec)
