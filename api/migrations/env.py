"""Intent: Connect Alembic to the Cerberus database.

Why: The URL comes from the settings only. This file does not configure logging, because
`fileConfig` would replace the Cerberus log handlers.
"""

import asyncio

from alembic import context
from sqlalchemy import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from cerberus.config import load_settings
from cerberus.platform.db.base import Base
from cerberus.platform.db.engine import async_url
from cerberus.platform.db.errors import MigrationOfflineError

# Why: each models module must be imported, or `alembic check` does not see its tables.
from cerberus.platform.identity import models as _identity_models  # noqa: F401
from cerberus.projects import models as _project_models  # noqa: F401


def run_on(connection: Connection) -> None:
    """Run the requested Alembic command on one connection.

    Functional: Compares column types and server defaults for `alembic check`.
    Technical: All revisions of one command run in one transaction.
    """
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_with_new_engine() -> None:
    """Connect with the configured URL, for the `alembic` developer command.

    Functional: Used only when the caller passes no connection.
    Technical: One unpooled asyncpg connection.
    Errors: ConfigInvalidError (a variable has a bad value).
    """
    engine = create_async_engine(
        async_url(load_settings().database_url), poolclass=NullPool, hide_parameters=True
    )
    try:
        async with engine.connect() as connection:
            await connection.run_sync(run_on)
    finally:
        await engine.dispose()


# Why: the SQL files need a real asyncpg connection, so `--sql` cannot work.
if context.is_offline_mode():
    raise MigrationOfflineError
if (shared := context.config.attributes.get("connection")) is not None:
    run_on(shared)
else:
    asyncio.run(run_with_new_engine())
