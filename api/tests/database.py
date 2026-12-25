"""Intent: Give the tests one temporary Postgres database for each test session.

Why: The admin URL is read at import, because `conftest.py` removes CERBERUS_* variables.
"""

import asyncio
import os
import uuid
from collections.abc import Awaitable, Callable, Iterator

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from cerberus.config import load_settings
from cerberus.platform.bootstrap import migrate_database
from cerberus.platform.db import create_database_engine, create_session_factory

ADMIN_URL = os.environ.get("CERBERUS_TEST_DATABASE_URL")

SCHEMA_QUERIES = (
    "SELECT table_name, column_name, data_type, udt_name, is_nullable, column_default, "
    "character_maximum_length FROM information_schema.columns "
    "WHERE table_schema = 'public' ORDER BY 1, 2",
    "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) FROM pg_constraint "
    "WHERE connamespace = 'public'::regnamespace ORDER BY 1, 2",
    "SELECT tablename, indexname, indexdef FROM pg_indexes "
    "WHERE schemaname = 'public' ORDER BY 1, 2",
    "SELECT version_num FROM alembic_version",
)

type Factory = async_sessionmaker[AsyncSession]


def run_sql(url: str, *statements: str) -> list[tuple[object, ...]]:
    """Run statements in autocommit mode and return the rows of the last one."""

    async def run() -> list[tuple[object, ...]]:
        """Open one connection for all statements."""
        driver_url = make_url(url).set(drivername="postgresql+asyncpg")
        engine = create_async_engine(driver_url, poolclass=NullPool, isolation_level="AUTOCOMMIT")
        rows: list[tuple[object, ...]] = []
        try:
            async with engine.connect() as connection:
                for statement in statements:
                    result = await connection.execute(text(statement))
                    rows = [tuple(row) for row in result] if result.returns_rows else []
        finally:
            await engine.dispose()
        return rows

    return asyncio.run(run())


def schema(url: str) -> list[list[tuple[object, ...]]]:
    return [run_sql(url, query) for query in SCHEMA_QUERIES]


def table_names(url: str) -> set[object]:
    return {row[0] for row in run_sql(url, SCHEMA_QUERIES[0])}


def run_with_sessions(check: Callable[[Factory], Awaitable[None]]) -> None:
    async def main() -> None:
        engine = create_database_engine(load_settings())
        try:
            await check(create_session_factory(engine))
        finally:
            await engine.dispose()

    asyncio.run(main())


@pytest.fixture(scope="session")
def session_database() -> Iterator[str]:
    if not ADMIN_URL:
        reason = "Set CERBERUS_TEST_DATABASE_URL to run the database tests."
        if os.environ.get("CI"):
            pytest.fail(reason)
        pytest.skip(reason)
    name = f"cerberus_test_{uuid.uuid4().hex}"
    run_sql(ADMIN_URL, f'CREATE DATABASE "{name}"')
    try:
        yield make_url(ADMIN_URL).set(database=name).render_as_string(hide_password=False)
    finally:
        run_sql(ADMIN_URL, f'DROP DATABASE "{name}" WITH (FORCE)')


@pytest.fixture
def empty_database(session_database: str, monkeypatch: pytest.MonkeyPatch) -> str:
    """Return the URL of a database without tables, also set as the configured URL."""
    run_sql(session_database, "DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
    monkeypatch.setenv("CERBERUS_DATABASE_URL", session_database)
    return session_database


@pytest.fixture
def migrated_database(empty_database: str) -> str:
    """Return the URL of a database at the newest revision with the seeded rows."""
    asyncio.run(migrate_database(load_settings()))
    return empty_database
