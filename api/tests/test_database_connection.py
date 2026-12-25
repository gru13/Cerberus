"""Intent: Test the failures of the database connection."""

import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import text

from cerberus.config import load_settings
from cerberus.main import create_app
from cerberus.platform.db import (
    DatabaseUnavailableError,
    SessionDep,
    create_database_engine,
    create_session_factory,
    session_scope,
)
from cerberus.platform.db.engine import async_url

PASSWORD = "hunter2" + "-very-private"
DOWN_URL = f"postgresql://cerberus:{PASSWORD}@127.0.0.1:1/cerberus"


def add_count_route(app: FastAPI) -> None:
    @app.get("/count")
    async def count(session: SessionDep) -> int:
        return (await session.execute(text("SELECT 1"))).scalar_one()


@pytest.mark.parametrize("scheme", ["postgresql", "postgresql+asyncpg"])
def test_url_uses_asyncpg_and_hides_the_password(scheme: str) -> None:
    url = async_url(SecretStr(f"{scheme}://u:{PASSWORD}@db/c?sslmode=require"))

    assert url.drivername == "postgresql+asyncpg"
    assert dict(url.query) == {"ssl": "require"}
    assert PASSWORD not in f"{url} {url!r}"


def test_api_starts_when_the_database_is_down(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CERBERUS_DATABASE_URL", DOWN_URL)
    app = create_app()
    add_count_route(app)

    with TestClient(app) as client:
        assert client.get("/api/v1/hello").status_code == 200
        response = client.get("/count")

    assert response.status_code == 503
    assert response.json()["code"] == "database.unavailable"
    assert response.json()["details"] == {"reason": "ConnectionRefusedError"}
    output = capsys.readouterr().out + response.text
    assert PASSWORD not in output
    assert "postgresql://" not in output


def test_wrong_password_does_not_leak(empty_database: str, monkeypatch: pytest.MonkeyPatch) -> None:
    # Why: a server with `trust` auth accepts each password, but no server accepts this role.
    url = async_url(SecretStr(empty_database)).set(username="cerberus_no_role", password=PASSWORD)
    monkeypatch.setenv("CERBERUS_DATABASE_URL", url.render_as_string(hide_password=False))

    async def connect() -> None:
        engine = create_database_engine(load_settings())
        try:
            async with session_scope(create_session_factory(engine)):
                pytest.fail("The session opens.")
        finally:
            await engine.dispose()

    with pytest.raises(DatabaseUnavailableError) as caught:
        asyncio.run(connect())

    assert caught.value.details["reason"] in {
        "InvalidPasswordError",
        "InvalidAuthorizationSpecificationError",
    }
    assert PASSWORD not in f"{caught.value.to_text()} {caught.value.__cause__}"


def test_lost_connection_is_unavailable(empty_database: str) -> None:
    async def lose() -> None:
        engine = create_database_engine(load_settings())
        try:
            async with session_scope(create_session_factory(engine)) as session:
                pid = (await session.execute(text("SELECT pg_backend_pid()"))).scalar_one()
                async with engine.connect() as other:
                    await other.execute(text(f"SELECT pg_terminate_backend({int(pid)}, 5000)"))
                await session.execute(text("SELECT 1"))
        finally:
            await engine.dispose()

    with pytest.raises(DatabaseUnavailableError):
        asyncio.run(lose())
