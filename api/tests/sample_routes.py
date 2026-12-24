"""Intent: Give the tests an app with one route for each kind of error."""

from typing import ClassVar

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict

from cerberus.errors import CerberusError
from cerberus.main import create_app

SECRET = "sk-" + "ant-" + "a1" * 12


class SampleConflictError(CerberusError):
    code: ClassVar[str] = "test.conflict"
    message: ClassVar[str] = "The sample step fails."
    http_status: ClassVar[int] = 409


class SampleServerError(CerberusError):
    code: ClassVar[str] = "test.server"
    message: ClassVar[str] = "The sample server step fails."
    http_status: ClassVar[int] = 503


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    count: int
    tags: dict[str, int] = {}


class Out(BaseModel):
    count: int


def add_sample_routes(app: FastAPI) -> None:
    router = APIRouter()

    @router.get("/conflict")
    def conflict() -> None:
        raise SampleConflictError(details={"run_id": "r1"})

    @router.get("/server")
    async def server() -> None:
        raise SampleServerError

    @router.get("/http/{status}")
    def http(status: int) -> None:
        raise HTTPException(status, detail=f"free text {SECRET}", headers={"X-Extra": "1"})

    @router.post("/body")
    def body(payload: Body) -> None: ...

    @router.get("/crash")
    def crash() -> None:
        reason = f"boom password: hunter2 {SECRET}"
        raise ZeroDivisionError(reason)

    @router.get("/bad-output")
    def bad_output() -> Out:
        return {"count": "full user code"}  # ty: ignore[invalid-explicit-return]

    app.include_router(router)


def make_app() -> FastAPI:
    app = create_app()
    add_sample_routes(app)
    return app


def make_client() -> TestClient:
    return TestClient(make_app(), raise_server_exceptions=False)
