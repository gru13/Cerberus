"""Intent: Define the errors of the identity module."""

from typing import ClassVar

from cerberus.errors import CerberusError


class IdentityMissingError(CerberusError):
    """The database has no row, or no table, for the local user."""

    code: ClassVar[str] = "identity.missing"
    message: ClassVar[str] = "The database does not have the local user."
    http_status: ClassVar[int] = 503


class RoleMissingError(CerberusError):
    """The user has none of the roles that the endpoint accepts."""

    code: ClassVar[str] = "auth.role_missing"
    message: ClassVar[str] = "The user does not have the necessary role."
    http_status: ClassVar[int] = 403
