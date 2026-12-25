"""Intent: Open one database session with one transaction."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Annotated

import asyncpg
from fastapi import Depends, Request
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from cerberus.platform.db.errors import DatabaseUnavailableError, cause_details

# Why: asyncpg raises some connect errors without a SQLAlchemy wrapper. TypeError and
# ValueError come from a bad URL option.
CONNECT_ERRORS = (
    OSError,
    TypeError,
    ValueError,
    SQLAlchemyError,
    asyncpg.PostgresError,
    asyncpg.InterfaceError,
)


@asynccontextmanager
async def session_scope(
    factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[AsyncSession]:
    """Give a session in one transaction.

    Functional: Commits when the block ends normally. Rolls back when the block raises.
    Technical: Connects before the block, so a connect error cannot look like a block error.
    Errors: DatabaseUnavailableError (no connection, or the connection is lost).
    """
    async with factory() as session:
        try:
            await session.connection()
        except CONNECT_ERRORS as exc:
            raise DatabaseUnavailableError(details=cause_details(exc)) from exc
        try:
            yield session
            await session.commit()
        except DBAPIError as exc:
            if not exc.connection_invalidated:
                raise
            raise DatabaseUnavailableError(details=cause_details(exc)) from exc


async def get_session(request: Request) -> AsyncGenerator[AsyncSession]:
    """Give the FastAPI request its session.

    Functional: Commits when the endpoint returns. Rolls back when the endpoint raises.
    Technical: Uses the session factory that the lifespan puts on the application state.
    Errors: DatabaseUnavailableError (no connection, or the connection is lost).
    """
    async with session_scope(request.app.state.session_factory) as session:
        yield session


# Why: "function" scope commits before the response goes out, so a failed commit gives an error.
type SessionDep = Annotated[AsyncSession, Depends(get_session, scope="function")]
