"""Intent: Run the Postgres client tools without a shell."""

import os
import subprocess
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import IO

from pydantic import BaseModel, ConfigDict, SecretStr

from cerberus.config import Settings
from cerberus.platform.backup.errors import (
    BackupToolError,
    BackupToolMissingError,
    BackupToolTimeoutError,
)
from cerberus.platform.constants import KB
from cerberus.platform.db.engine import CONNECT_TIMEOUT_S, async_url

TOOL_TIMEOUT_S = 3600
ERROR_BYTES_MAX = 64 * KB
ERROR_FILE_NAME = "postgres-tool-error.txt"
SQL_DIR = Path(__file__).resolve().parent / "sql"
# Why: the text of a tool can hold row data, so an error gives only one of these reasons.
REASONS = (
    ("password authentication failed", "The server rejects the password."),
    ("no password supplied", "The server needs a password."),
    ("could not connect", "The tool cannot connect to the server."),
    ("connection to server", "The tool cannot connect to the server."),
    ("server version mismatch", "The tool is older than the server."),
    ("unsupported version", "The dump is from a newer Postgres tool."),
    ("permission denied", "The database role does not have a necessary permission."),
    ("must be owner", "The database role does not own a necessary object."),
    ("lock timeout", "A different session holds a database lock."),
    ("No space left", "A disk is full."),
)
REASON_UNKNOWN = "Read the error file."


# ==================== DATA ====================


# :::sch:::
class PgTarget(BaseModel):
    """The connection values of the libpq tools."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    variables: dict[str, str]
    password: SecretStr | None
    error_file: Path


# ==================== HELPERS ====================


def read_sql(name: str) -> str:
    """Return the text of one SQL file of this module."""
    return (SQL_DIR / name).read_text(encoding="utf-8")


# one view for all
@contextmanager
def without_pg_environment() -> Generator[None]:
    """Remove the PG* variables of the user during a block.

    Functional: The database checks and the tools then reach the same database.
    Technical: asyncpg reads PG* variables for each value that the URL does not give. The
        variables come back at the end of the block.
    """
    removed = {name: os.environ.pop(name) for name in list(os.environ) if name.startswith("PG")}
    try:
        yield
    finally:
        os.environ.update(removed)


def pg_target(settings: Settings) -> PgTarget:
    """Convert the database URL to PG* environment variables.

    Functional: The tools reach the same server as the API.
    Technical: Merges the URL parts and the query, as the asyncpg dialect does; SQLAlchemy
        decodes percent-encoded values.
    """
    url = async_url(settings.database_url)
    options = url.translate_connect_args(username="user") | dict(url.query)
    names = {
        "host": "PGHOST",
        "port": "PGPORT",
        "user": "PGUSER",
        "database": "PGDATABASE",
        "ssl": "PGSSLMODE",
    }
    variables = {env: str(options[key]) for key, env in names.items() if options.get(key)}
    variables["PGCONNECT_TIMEOUT"] = str(CONNECT_TIMEOUT_S)
    variables["PGAPPNAME"] = "cerberus-backup"
    password = options.get("password")
    return PgTarget(
        variables=variables,
        password=SecretStr(str(password)) if password else None,
        error_file=settings.data_dir / "logs" / ERROR_FILE_NAME,
    )


def _environment(target: PgTarget) -> dict[str, str]:
    """Build the environment of one tool.

    Functional: The tool gets the variables of this process and the values of the target.
    Technical: The caller must be inside `without_pg_environment`, so that no PG* variable
        of the user reaches the tool.
    """
    env = os.environ | target.variables
    if target.password is not None:
        env["PGPASSWORD"] = target.password.get_secret_value()
    return env


def _keep_error_text(target: PgTarget, stderr: bytes) -> str:
    """Write the error text of a tool to a private file and return its path.

    Functional: The user can read what the tool says; logs and errors do not hold it.
    Technical: Removes the password, keeps the end, and writes with mode 0600.
    Limits: 64 KB; the next failure replaces the file.
    """
    if target.password is not None:
        stderr = stderr.replace(target.password.get_secret_value().encode(), b"[redacted]")
    try:
        target.error_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        target.error_file.unlink(missing_ok=True)
        descriptor = os.open(target.error_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as file:
            file.write(stderr[-ERROR_BYTES_MAX:])
    except OSError:
        return "not written"
    return str(target.error_file)


# ==================== CORE ====================


# :::inf:::
def run_tool(
    target: PgTarget, arguments: list[str], *, source: IO[bytes] | None, sink: IO[bytes] | None
) -> None:
    """Run one Postgres tool.

    Functional: The data goes through stdin and stdout; the tool never opens our files.
        Without a sink, the output is discarded.
    Technical: An argument list without a shell; `source` and `sink` must be real files.
    Limits: TOOL_TIMEOUT_S seconds.
    Errors: BackupToolMissingError, BackupToolTimeoutError, BackupToolError (exit code not 0).
    """
    tool = arguments[0]
    try:
        # Why: the program names are fixed and the arguments hold no user text.
        done = subprocess.run(  # noqa: S603
            arguments,
            stdin=source if source is not None else subprocess.DEVNULL,
            stdout=sink if sink is not None else subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            env=_environment(target),
            timeout=TOOL_TIMEOUT_S,
            check=False,
        )
    except FileNotFoundError as exc:
        raise BackupToolMissingError(details={"tool": tool}) from exc
    except subprocess.TimeoutExpired as exc:
        raise BackupToolTimeoutError(details={"tool": tool, "limit_s": TOOL_TIMEOUT_S}) from exc
    except OSError as exc:
        raise BackupToolError(details={"tool": tool, "reason": type(exc).__name__}) from exc
    if done.returncode != 0:
        text = done.stderr.decode(errors="replace")
        reason = next((why for mark, why in REASONS if mark in text), REASON_UNKNOWN)
        raise BackupToolError(
            details={
                "tool": tool,
                "exit_code": done.returncode,
                "reason": reason,
                "error_file": _keep_error_text(target, done.stderr),
            }
        )


# :::inf:::
def dump_database(target: PgTarget, dump: Path) -> None:
    """Write a custom format dump of the database to a new file.

    Functional: The dump is one consistent snapshot; the API can run.
    Technical: pg_dump writes to stdout, which is the file.
    Limits: 30 s wait for each table lock.
    Errors: BackupToolError and its subclasses.
    """
    with dump.open("xb") as sink:
        arguments = ["pg_dump", "--no-password", "--format=custom", "--lock-wait-timeout=30000"]
        run_tool(target, arguments, source=None, sink=sink)


# :::inf:::
def write_restore_script(target: PgTarget, dump: Path, script: Path) -> None:
    """Write the SQL that replaces the database with the content of a dump.

    Functional: The whole script exists before the database changes, so a bad dump changes
        nothing.
    Technical: Writes the schema reset, then the SQL of pg_restore, then the defaults of the
        schema public.
    Errors: BackupToolError and its subclasses.
    """
    with dump.open("rb") as source, script.open("xb") as sink:
        sink.write(read_sql("replace_schemas.sql").encode())
        sink.flush()
        arguments = ["pg_restore", "--no-owner", "--no-privileges", "--file=-"]
        run_tool(target, arguments, source=source, sink=sink)
        sink.seek(0, os.SEEK_END)
        sink.write(("\n" + read_sql("reset_public.sql")).encode())


# :::inf:::
def run_restore_script(target: PgTarget, script: Path) -> None:
    """Run the restore script in one transaction.

    Functional: All statements take effect, or none does.
    Technical: psql reads stdin with ON_ERROR_STOP and `--single-transaction`.
    Errors: BackupToolError and its subclasses.
    """
    arguments = [
        "psql",
        "--no-password",
        "--no-psqlrc",
        "--quiet",
        "--set=ON_ERROR_STOP=1",
        "--single-transaction",
        "--file=-",
    ]
    with script.open("rb") as source:
        run_tool(target, arguments, source=source, sink=None)
