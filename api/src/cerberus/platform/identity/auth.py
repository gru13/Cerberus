"""Intent: Find out who makes a request."""

import uuid
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.requests import HTTPConnection

from cerberus.platform.db.session import session_scope
from cerberus.platform.identity.errors import IdentityMissingError
from cerberus.platform.identity.models import Membership, Org, User
from cerberus.platform.identity.roles import Role

# ==================== DATA ====================


# :::sch:::out:::
# who is calling
class Principal(BaseModel):
    """The user who makes a request, in one organization."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    org_id: uuid.UUID
    user_id: uuid.UUID
    roles: frozenset[Role]


# ==================== INTERFACES ====================


# :::itf:::
@runtime_checkable
class AuthProvider(Protocol):
    """A way to find the principal of an HTTP or WebSocket connection."""

    async def authenticate(self, connection: HTTPConnection) -> Principal:
        """Return the principal of a connection."""
        ...


# ==================== CORE ====================


# :::prv:::
# trusts every caller
class LocalAuth:
    """The auth of local mode: every caller is the local user.

    Why: It trusts every caller. Story 8.1.5 limits who can call.
    """

    def __init__(
        self, factory: async_sessionmaker[AsyncSession], org_slug: str, handle: str
    ) -> None:
        """Keep the session factory and the names of the local identity."""
        self._factory = factory
        self._org_slug = org_slug
        self._handle = handle

    async def authenticate(self, connection: HTTPConnection) -> Principal:
        """Read the local user and its roles.

        Functional: Gives the same user for every connection; it does not read the connection.
        Technical: One joined select in its own session.
        Errors: IdentityMissingError (no row, or no tables), DatabaseUnavailableError.
        Why: An own short session lets story 8.2.2 make the request session depend on the
            principal without a cycle. Each request reads the database, so a role change
            applies at once.
        """
        query = (
            select(Membership.org_id, Membership.user_id, Membership.roles)
            .join(Org, Org.id == Membership.org_id)
            .join(User, User.id == Membership.user_id)
            .where(Org.slug == self._org_slug, User.handle == self._handle)
        )
        try:
            async with session_scope(self._factory) as session:
                row = (await session.execute(query)).one_or_none()
        except ProgrammingError as exc:
            raise IdentityMissingError from exc
        if row is None:
            raise IdentityMissingError
        roles = frozenset(Role(name) for name in row.roles)
        return Principal(org_id=row.org_id, user_id=row.user_id, roles=roles)
