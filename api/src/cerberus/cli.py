"""Intent: Provide the `cerberus` command line interface."""

import asyncio
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer

from cerberus import __version__
from cerberus.config import Settings, load_settings
from cerberus.errors import CerberusError, ConfigInvalidError
from cerberus.platform.logging import configure_logging

MIN_PYTHON = (3, 14)


# ==================== HELPERS ====================


def _version_callback(value: bool) -> None:
    """Print the version and stop when `--version` is given."""
    if value:
        typer.echo(f"cerberus {__version__}")
        raise typer.Exit


def _not_ready(command: str, story: str) -> None:
    """Tell the user that a command does not exist yet, then exit with code 1."""
    typer.echo(f"The {command} command is not ready. Story {story} adds it.", err=True)
    raise typer.Exit(code=1)


def _fail(error: CerberusError) -> typer.Exit:
    """Print an error for the terminal and return the exit with code 1."""
    typer.echo(error.to_text(), err=True)
    return typer.Exit(code=1)


# no traceback, ever
def _run[T](service: str, work: Callable[[Settings], T], unexpected: type[CerberusError]) -> T:
    """Load the settings, start the logger, then do the work of one command.

    Functional: A failure prints the reason and exits with code 1.
    Technical: An unknown exception becomes `unexpected`, which holds only its class name.
    """
    try:
        settings = load_settings()
        configure_logging(settings, service=service)
        return work(settings)
    except CerberusError as error:
        raise _fail(error) from None
    # Why: this is the CLI boundary; a traceback can show the database URL.
    except Exception as exc:  # noqa: BLE001
        raise _fail(unexpected(details={"reason": type(exc).__name__})) from None


def _check_config() -> bool:
    """Print PASS or FAIL for the configuration.

    Functional: Returns False and names each bad variable when the config is bad.
    Technical: Loads the settings once; writes nothing to disk.
    """
    try:
        load_settings()
    except ConfigInvalidError as error:
        typer.echo(f"FAIL {error.to_text()}")
        return False
    typer.echo("PASS The configuration is valid.")
    return True


def _check_python() -> bool:
    """Print PASS or FAIL for the Python version.

    Functional: Returns False when the version is older than 3.14.
    Technical: Compares `sys.version_info`.
    """
    found = sys.version.split()[0]
    if sys.version_info[:2] >= MIN_PYTHON:
        typer.echo(f"PASS The Python version is {found}.")
        return True
    typer.echo(f"FAIL The Python version must be 3.14 or later. It is {found}.")
    return False


def _check_application() -> bool:
    """Print PASS or FAIL for the load of the API application.

    Functional: Returns False and names the error class when the application does not load.
    Technical: Imports and builds the application; starts no server.
    """
    try:
        from cerberus.main import create_app

        create_app()
    # Why: doctor is a boundary; it must report any load failure instead of crashing.
    except Exception as exc:  # noqa: BLE001
        typer.echo(f"FAIL The API application does not load: {type(exc).__name__}.")
        return False
    typer.echo("PASS The API application loads.")
    return True


# ==================== CORE ====================


# Why: the commands below need this object, so it cannot go last.
app = typer.Typer(
    name="cerberus",
    help="Cerberus platform commands.",
    no_args_is_help=True,
    add_completion=False,
)


# :::app:::
@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version", callback=_version_callback, is_eager=True, help="Show the version."
        ),
    ] = False,
) -> None:
    """Cerberus platform commands."""


# :::app:::
@app.command()
def api(
    host: Annotated[
        str, typer.Option(help="Address to bind. Keep 127.0.0.1 in local mode.")
    ] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port to listen on.")] = 8000,
    reload: Annotated[
        bool, typer.Option(help="Reload on code changes (development only).")
    ] = False,
) -> None:
    """Start the HTTP API server.

    Functional: A bad config or log directory prints the reason and exits with code 1.
    Technical: Checks both before uvicorn starts; uvicorn keeps our log handlers.
    """
    import uvicorn

    try:
        configure_logging(load_settings(), service="api")
    except CerberusError as error:
        raise _fail(error) from None
    uvicorn.run(
        "cerberus.main:app",
        host=host,
        port=port,
        reload=reload,
        log_config=None,
        access_log=False,
    )


# :::app:::
@app.command()
def worker() -> None:
    """Start the job worker (story 8.5.1)."""
    _not_ready("worker", "8.5.1")


# :::app:::
@app.command()
def migrate() -> None:
    """Upgrade the database, then create the local user in local mode.

    Functional: Safe to run again. A failure prints the reason and exits with code 1.
    Technical: Holds a Postgres advisory lock, so two processes do not race.
    """
    from cerberus.platform.bootstrap import migrate_database
    from cerberus.platform.db.errors import MigrationFailedError

    upgrade = _run(
        "migrate",
        lambda settings: asyncio.run(migrate_database(settings)),
        MigrationFailedError,
    )
    typer.echo(f"The database is ready at revision {upgrade.revision_after}.")


# :::app:::
@app.command()
def sync() -> None:
    """Register, build, and test the projects of the content repository.

    Functional: Prints one line for each project. Exits with code 1 when a project is broken.
    Technical: Fetches CERBERUS_CONTENT_URL with git; builds and tests each new version with
        Docker.
    """
    from cerberus.projects.errors import SyncFailedError
    from cerberus.projects.sync import sync_content

    typer.echo("The first build of a project can take some minutes.")
    result = _run("sync", lambda settings: asyncio.run(sync_content(settings)), SyncFailedError)
    for project in result.projects:
        typer.echo(f"{project.name}: {project.status}.")
        if project.failure:
            typer.echo(f"  {project.failure}")
        if project.test_count is not None:
            typer.echo(f"  The image is ready. Tests that pass: {project.test_count}.")
    counts = Counter(project.status for project in result.projects)
    names = ("added", "changed", "removed", "broken", "unchanged")
    typer.echo(f"Sync complete: {', '.join(f'{counts[name]} {name}' for name in names)}.")
    if counts["broken"]:
        raise typer.Exit(code=1)


# :::app:::
@app.command()
def backup(
    output: Annotated[
        Path | None,
        typer.Option(help="New file for the backup. Default: <data dir>/backups."),
    ] = None,
) -> None:
    """Save the database and the data files into one archive.

    Functional: Prints the path of the new file. It never replaces a file.
    Technical: Needs pg_dump 18 on PATH. The API can run.
    """
    from cerberus.platform.backup import create_backup
    from cerberus.platform.backup.errors import BackupError

    result = _run("backup", lambda settings: create_backup(settings, output), BackupError)
    typer.echo(f"The backup is in {result.path}.")
    typer.echo("The backup does not hold secret.key.")
    if result.files_skipped:
        typer.echo(f"The backup skips {result.files_skipped} files that are not blobs.")


# :::app:::
@app.command()
def restore(
    file: Annotated[Path, typer.Argument(help="Backup file, or a name in <data dir>/backups.")],
    replace: Annotated[
        bool, typer.Option("--replace", help="Overwrite the data that the target holds.")
    ] = False,
) -> None:
    """Restore the database and the data files from a backup.

    Functional: Stop the API first. A failure keeps the old data.
    Technical: Needs pg_restore 18 and psql 18 on PATH.
    """
    from cerberus.platform.backup import restore_backup
    from cerberus.platform.backup.errors import BackupError

    result = _run(
        "restore",
        lambda settings: restore_backup(settings, file, replace=replace),
        BackupError,
    )
    typer.echo(f"The restore is complete. The database is at revision {result.revision_after}.")


# :::app:::
@app.command()
def doctor() -> None:
    """Check that this machine can run Cerberus.

    Functional: Prints PASS or FAIL per check and exits 1 when any check fails.
    Technical: Checks the config, the Python version, and the app; later stories add checks.
    """
    results = [_check_config(), _check_python(), _check_application()]
    if not all(results):
        raise typer.Exit(code=1)
    typer.echo("All checks pass.")
