"""Intent: Build the async database engine of one process."""

from pydantic import SecretStr
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from cerberus.config import Settings

ASYNC_DRIVER = "postgresql+asyncpg"
POOL_SIZE = 5
POOL_OVERFLOW_MAX = 10
POOL_TIMEOUT_S = 10
CONNECT_TIMEOUT_S = 5


def async_url(database_url: SecretStr) -> URL:
    """Return the SQLAlchemy URL that uses asyncpg.

    Functional: Accepts `postgresql://` and `postgresql+asyncpg://`; the driver is always asyncpg.
    Technical: Renames `sslmode` to `ssl`, because asyncpg does not know the libpq name.
    Why: The URL object hides the password when code prints it.
    """
    url = make_url(database_url.get_secret_value()).set(drivername=ASYNC_DRIVER)
    ssl_mode = url.query.get("sslmode")
    if ssl_mode is None:
        return url
    return url.difference_update_query(["sslmode"]).update_query_dict({"ssl": ssl_mode})


def create_database_engine(settings: Settings) -> AsyncEngine:
    """Create the engine for the configured database.

    Functional: Does not connect; the first query opens the first connection.
    Technical: Queue pool with pre-ping, so a database restart does not break a request.
        `hide_parameters` keeps row values out of error texts.
    Limits: 5 pooled and 10 extra connections; 10 s pool wait; 5 s connect timeout.
    """
    return create_async_engine(
        async_url(settings.database_url),
        pool_size=POOL_SIZE,
        max_overflow=POOL_OVERFLOW_MAX,
        pool_timeout=POOL_TIMEOUT_S,
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={"timeout": CONNECT_TIMEOUT_S},
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create the session factory of an engine.

    Functional: Objects stay readable after a commit.
    Technical: `expire_on_commit=False`, because async code cannot reload an attribute lazily.
    """
    return async_sessionmaker(engine, expire_on_commit=False)
