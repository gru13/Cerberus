"""Intent: Test the session of one HTTP request."""

import asyncio
import json

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import text

from cerberus.config import load_settings
from cerberus.main import create_app
from cerberus.platform.db import SessionDep, create_database_engine

PASSWORD = "hunter2" + "-very-private"


def add_routes(app: FastAPI) -> None:
    @app.post("/write")
    async def write(session: SessionDep, fail: bool = False) -> None:
        await session.execute(text("INSERT INTO notes VALUES (1)"))
        if fail:
            raise HTTPException(409)

    @app.get("/count")
    async def count(session: SessionDep) -> int:
        return (await session.execute(text("SELECT count(*) FROM notes"))).scalar_one()

    @app.post("/duplicate")
    async def duplicate(session: SessionDep) -> None:
        await session.execute(text("CREATE TEMP TABLE t (v text PRIMARY KEY) ON COMMIT DROP"))
        for _ in range(2):
            await session.execute(text("INSERT INTO t VALUES (:v)"), {"v": PASSWORD})


def test_request_commits_or_rolls_back(empty_database: str) -> None:
    app = create_app()
    add_routes(app)

    with TestClient(app) as client:
        assert client.get("/count").status_code == 500
        create_notes()
        assert client.post("/write").status_code == 200
        assert client.post("/write?fail=true").status_code == 409
        assert client.get("/count").json() == 1


def create_notes() -> None:
    async def create() -> None:
        engine = create_database_engine(load_settings())
        async with engine.begin() as connection:
            await connection.execute(text("CREATE TABLE notes (v int)"))
        await engine.dispose()

    asyncio.run(create())


def test_sql_error_log_has_no_row_values(
    empty_database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    app = create_app()
    add_routes(app)

    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.post("/duplicate").status_code == 500

    output = capsys.readouterr().out
    lines = [json.loads(line) for line in output.splitlines()]
    assert "request.fail" in [line["event"] for line in lines]
    assert PASSWORD not in output
