"""Intent: Run one SQL file of a migration inside the transaction of Alembic."""

from pathlib import Path
from typing import Literal

import asyncpg
from alembic import op
from sqlalchemy.engine import AdaptedConnection

from cerberus.platform.db import migrate
from cerberus.platform.db.errors import (
    MigrationFailedError,
    MigrationSqlFileError,
    cause_details,
)

type Direction = Literal["up", "down"]


def _read_sql(name: str) -> str:
    """Read the text of one file below `migrations/sql`.

    Functional: A file that holds only comments and blank lines counts as empty.
    Technical: UTF-8 text.
    Errors: MigrationSqlFileError (the file is missing or empty).
    """
    path = migrate.MIGRATIONS_DIR / "sql" / name
    try:
        sql = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise MigrationSqlFileError(details={**cause_details(exc), "file": name}) from exc
    if all(not line.strip() or line.strip().startswith("--") for line in sql.splitlines()):
        raise MigrationSqlFileError(details={"reason": "EmptyFile", "file": name})
    return sql


def run_sql_file(revision_file: str, direction: Direction) -> None:
    """Run the SQL file that has the same base name as a revision file.

    Functional: `py/x.py` runs `sql/up/x.sql` or `sql/down/x.sql`. The statements commit or
        roll back together with the revision.
    Technical: asyncpg `execute` without arguments takes many statements. SQLAlchemy sends
        BEGIN only before its own first statement, so a `SELECT 1` runs before the file.
    Limits: The file must not hold BEGIN or COMMIT. `revision_file` is the `__file__` of a
        revision, never user input.
    Errors: MigrationSqlFileError (the file is missing, empty, or not UTF-8), MigrationFailedError
        (a statement fails).
    """
    name = f"{direction}/{Path(revision_file).stem}.sql"
    sql = _read_sql(name)
    connection = op.get_bind()
    connection.exec_driver_sql("SELECT 1")
    adapted = connection.connection.dbapi_connection
    if not isinstance(adapted, AdaptedConnection):
        raise MigrationSqlFileError(details={"reason": "NotAsyncpg", "file": name})
    try:
        adapted.run_async(lambda driver: driver.execute(sql))
    except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError) as exc:
        raise MigrationFailedError(details={**cause_details(exc), "file": name}) from exc
