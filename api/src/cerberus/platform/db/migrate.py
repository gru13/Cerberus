"""Intent: Upgrade the database schema to the newest revision, one process at a time."""

import io
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.util import CommandError
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Connection, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool

from cerberus.config import Settings
from cerberus.platform.db.engine import CONNECT_TIMEOUT_S, async_url
from cerberus.platform.db.errors import (
    DatabaseUnavailableError,
    MigrationFailedError,
    MigrationsMissingError,
    cause_details,
)
from cerberus.platform.db.session import CONNECT_ERRORS

# Why: `api/migrations` is beside `api/src`; the package is installed in editable mode.
MIGRATIONS_DIR = Path(__file__).resolve().parents[4] / "migrations"
# Why: any fixed number works; all Cerberus processes must use the same one.
LOCK_KEY = 4_367_012_001
LOCK_TIMEOUT_MS = 60_000


class Upgrade(BaseModel):
    """The result of one upgrade."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    database: str
    revision_before: str | None
    revision_after: str | None


def alembic_config(connection: Connection | None = None) -> Config:
    """Build the Alembic configuration without an ini file.

    Functional: Alembic uses the given connection and does not print or configure logging.
    Technical: Passes the connection to `migrations/env.py` through `attributes`.
    Errors: MigrationsMissingError (the directory is not there).
    """
    if not (MIGRATIONS_DIR / "env.py").is_file():
        raise MigrationsMissingError(details={"path": str(MIGRATIONS_DIR)})
    config = Config(stdout=io.StringIO())
    location = str(MIGRATIONS_DIR).replace("%", "%%")
    config.set_main_option("script_location", location)
    config.set_main_option("path_separator", "newline")
    config.set_main_option("version_locations", f"{location}/py")
    config.attributes["connection"] = connection
    return config


def _upgrade_to_head(connection: Connection) -> tuple[str | None, str | None]:
    """Run all new revisions and return the revision before and after.

    Functional: Does nothing when the database is at the newest revision.
    Technical: Alembic runs the revisions in one transaction.
    """
    before = MigrationContext.configure(connection).get_current_revision()
    connection.commit()
    command.upgrade(alembic_config(connection), "head")
    after = MigrationContext.configure(connection).get_current_revision()
    connection.commit()
    return before, after


async def _lock(connection: AsyncConnection) -> None:
    """Take the migration lock of the database.

    Functional: Waits while another process migrates.
    Technical: Session advisory lock; the server releases it when the connection closes.
    Limits: `lock_timeout` is 60 s for this lock and for each table lock of a migration.
    """
    await connection.execute(text(f"SET lock_timeout = {int(LOCK_TIMEOUT_MS)}"))
    await connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": LOCK_KEY})
    await connection.commit()


@asynccontextmanager
async def upgraded_database(settings: Settings) -> AsyncGenerator[tuple[AsyncConnection, Upgrade]]:
    """Upgrade the database, then hold the migration lock during the block.

    Functional: Gives the connection for the steps that must follow the upgrade.
    Technical: One unpooled connection holds the lock; closing it releases the lock.
    Errors: DatabaseUnavailableError, MigrationFailedError (also for an error in the block),
        MigrationsMissingError.
    """
    alembic_config()
    url = async_url(settings.database_url)
    try:
        engine = create_async_engine(
            url,
            poolclass=NullPool,
            hide_parameters=True,
            connect_args={"timeout": CONNECT_TIMEOUT_S},
        )
    # Why: a bad URL option can fail here, before the first connection.
    except CONNECT_ERRORS as exc:
        raise DatabaseUnavailableError(details=cause_details(exc)) from exc
    try:
        try:
            connection = await engine.connect()
        except CONNECT_ERRORS as exc:
            raise DatabaseUnavailableError(details=cause_details(exc)) from exc
        try:
            await _lock(connection)
            before, after = await connection.run_sync(_upgrade_to_head)
            name = url.database or "default"
            yield (
                connection,
                Upgrade(database=name, revision_before=before, revision_after=after),
            )
        except (SQLAlchemyError, CommandError, OSError) as exc:
            raise MigrationFailedError(details=cause_details(exc)) from exc
        finally:
            await connection.close()
    finally:
        await engine.dispose()
