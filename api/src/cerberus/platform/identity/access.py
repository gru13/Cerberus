"""Intent: Give endpoints the principal of a request with a role check."""

from collections.abc import AsyncGenerator, Callable
from typing import Annotated

from fastapi import Depends
from starlette.requests import HTTPConnection

from cerberus.platform.identity.auth import Principal
from cerberus.platform.identity.errors import RoleMissingError
from cerberus.platform.identity.roles import Role
from cerberus.platform.logging import LogContext, log_context
from cerberus.platform.providers import ProvidersDep


# :::dep:::
# adds ids to logs
async def current_principal(
    connection: HTTPConnection, providers: ProvidersDep
) -> AsyncGenerator[Principal]:
    """Give the principal of the request, and put its ids on the log lines.

    Functional: Log lines of the endpoint carry `org_id` and `user_id` (decision 0001 rule 4).
    Technical: A yield dependency, so the log context ends with the request.
    Errors: IdentityMissingError, DatabaseUnavailableError.
    """
    principal = await providers.auth.authenticate(connection)
    context = LogContext(org_id=str(principal.org_id), user_id=str(principal.user_id))
    with log_context(context):
        yield principal


# :::dep:::
type PrincipalDep = Annotated[Principal, Depends(current_principal)]


# :::dep:::
# one role is enough
def require_role(role: Role, *others: Role) -> Callable[[Principal], Principal]:
    """Make a dependency that accepts a user with at least one of the roles.

    Functional: Roles do not include each other: `admin` does not imply `author`.
    Technical: Returns a closure over the accepted set; it depends on PrincipalDep.
    Errors: RoleMissingError (at request time, the user has none of the roles).
    """
    accepted = frozenset((role, *others))

    def check_role(principal: PrincipalDep) -> Principal:
        """Return the principal if it has an accepted role.

        Functional: Stops the request with 403 and the accepted role names.
        Technical: A set intersection; no I/O.
        Errors: RoleMissingError (no accepted role).
        """
        if principal.roles.isdisjoint(accepted):
            raise RoleMissingError(details={"roles": ", ".join(sorted(accepted))})
        return principal

    return check_role
