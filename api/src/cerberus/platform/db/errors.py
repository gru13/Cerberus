"""Intent: Define the errors of the database module."""

from typing import ClassVar

from cerberus.errors import CerberusError


class DatabaseUnavailableError(CerberusError):
    """The process cannot connect to the database, or it loses the connection."""

    code: ClassVar[str] = "database.unavailable"
    message: ClassVar[str] = "The database is not available."
    http_status: ClassVar[int] = 503


class MigrationFailedError(CerberusError):
    """A migration or the seed step fails."""

    code: ClassVar[str] = "database.migration.failed"
    message: ClassVar[str] = "The database migration fails."


class MigrationSqlFileError(MigrationFailedError):
    """A SQL file of a migration is missing or empty."""

    code: ClassVar[str] = "database.migration.sql_file"
    message: ClassVar[str] = "A migration SQL file fails."


class MigrationOfflineError(MigrationFailedError):
    """A developer asks Alembic for offline mode."""

    code: ClassVar[str] = "database.migration.offline"
    message: ClassVar[str] = "Migrations do not support offline mode."


class MigrationsMissingError(CerberusError):
    """The installation has no migrations directory."""

    code: ClassVar[str] = "database.migrations.missing"
    message: ClassVar[str] = "The migrations directory is missing."


def cause_details(error: BaseException) -> dict[str, str | int | float | bool | None]:
    """Name the root cause of a database error, without its text.

    Functional: Gives a class name, such as `InvalidPasswordError`; it holds no URL or values.
    Technical: Follows `orig` (SQLAlchemy) and `__cause__` links to the driver error.
    Limits: 10 links.
    """
    for _ in range(10):
        inner = getattr(error, "orig", None) or error.__cause__
        if inner is None:
            break
        error = inner
    return {"reason": type(error).__name__}
