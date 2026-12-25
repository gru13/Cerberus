"""Intent: Read the database facts that a backup operation needs."""

import asyncio
from collections.abc import Awaitable, Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool

from cerberus.config import Settings
from cerberus.platform.backup.errors import BackupError
from cerberus.platform.backup.postgres_tools import read_sql
from cerberus.platform.db.engine import CONNECT_TIMEOUT_S, async_url
from cerberus.platform.db.errors import DatabaseUnavailableError, cause_details
from cerberus.platform.db.session import CONNECT_ERRORS

# Why: `cerberus migrate` makes at most one row in each of these tables on a first start.
SEEDED_TABLES = frozenset({"orgs", "users", "memberships"})
CLIENT_CHECKS_MAX = 10
CLIENT_WAIT_S = 0.2


# ==================== HELPERS ====================


def _query[T](settings: Settings, work: Callable[[AsyncConnection], Awaitable[T]]) -> T:
    """Run read-only work on one new connection.

    Functional: The connection closes before the function returns.
    Technical: An unpooled asyncpg engine inside `asyncio.run`.
    Errors: DatabaseUnavailableError (no connection), BackupError (a query fails).
    """

    async def main() -> T:
        """Open the engine, run the work, and close the engine.

        Functional: Returns the result of the work.
        Technical: Disposes the engine also when the work fails.
        """
        engine = create_async_engine(
            async_url(settings.database_url),
            poolclass=NullPool,
            hide_parameters=True,
            connect_args={"timeout": CONNECT_TIMEOUT_S},
        )
        try:
            try:
                connection = await engine.connect()
            except CONNECT_ERRORS as exc:
                raise DatabaseUnavailableError(details=cause_details(exc)) from exc
            try:
                return await work(connection)
            finally:
                await connection.close()
        finally:
            await engine.dispose()

    try:
        return asyncio.run(main())
    except CONNECT_ERRORS as exc:
        raise BackupError(details=cause_details(exc)) from exc


async def _revision(connection: AsyncConnection) -> str | None:
    """Return the Alembic revision of the database, or None without a schema.

    Functional: A database that was never migrated has no revision.
    Technical: Looks for the table first, so no query fails.
    """
    exists = await connection.scalar(text("SELECT to_regclass('public.alembic_version')"))
    if exists is None:
        return None
    return await connection.scalar(text("SELECT version_num FROM public.alembic_version"))


async def _has_rows(connection: AsyncConnection) -> bool:
    """Return True when the database holds more than a first start makes.

    Functional: Also counts the tables that later migrations add.
    Technical: Reads at most two rows of each table of `pg_tables`.
    """
    tables = (await connection.execute(text(read_sql("list_tables.sql")))).all()
    for name, schema, table in tables:
        if schema == "public" and table == "alembic_version":
            continue
        # Why: the name comes from `format('%I.%I')` of the server, which quotes it.
        query = f"SELECT count(*) FROM (SELECT 1 FROM {name} LIMIT 2) AS found"  # noqa: S608
        allowed = 1 if schema == "public" and table in SEEDED_TABLES else 0
        if await connection.scalar(text(query)) > allowed:
            return True
    return False


async def _other_clients(connection: AsyncConnection) -> int:
    """Return the number of other clients, after a short wait for them to leave.

    Functional: A session that is closing does not count.
    Technical: Ends the transaction between reads, because the view is fixed inside one.
    Limits: 10 reads, 0.2 s apart.
    """
    count = 0
    for _ in range(CLIENT_CHECKS_MAX):
        count = await connection.scalar(text(read_sql("count_clients.sql"))) or 0
        await connection.rollback()
        if count == 0:
            break
        await asyncio.sleep(CLIENT_WAIT_S)
    return count


# ==================== CORE ====================


# :::srv:::read:::
def database_revision(settings: Settings) -> str | None:
    """Return the revision of the database."""
    return _query(settings, _revision)


# :::srv:::read:::
def database_has_data(settings: Settings) -> bool:
    """Return True when a restore would destroy data in the database."""
    return _query(settings, _has_rows)


# :::srv:::read:::
def database_clients(settings: Settings) -> int:
    """Return the number of other clients of the database."""
    return _query(settings, _other_clients)
