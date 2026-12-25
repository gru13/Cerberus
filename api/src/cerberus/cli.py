"""Intent: Provide the `cerberus` command line interface (api, worker, migrate, doctor)."""

import asyncio
import sys
from typing import Annotated

import typer

from cerberus import __version__
from cerberus.config import load_settings
from cerberus.errors import CerberusError, ConfigInvalidError
from cerberus.platform.logging import configure_logging

app = typer.Typer(
    name="cerberus",
    help="Cerberus platform commands.",
    no_args_is_help=True,
    add_completion=False,
)

MIN_PYTHON = (3, 14)


def _version_callback(value: bool) -> None:
    """Print the version and stop when `--version` is given."""
    if value:
        typer.echo(f"cerberus {__version__}")
        raise typer.Exit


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
        typer.echo(error.to_text(), err=True)
        raise typer.Exit(code=1) from None
    uvicorn.run(
        "cerberus.main:app",
        host=host,
        port=port,
        reload=reload,
        log_config=None,
        access_log=False,
    )


def _not_ready(command: str, story: str) -> None:
    """Tell the user that a command does not exist yet, then exit with code 1."""
    typer.echo(f"The {command} command is not ready. Story {story} adds it.", err=True)
    raise typer.Exit(code=1)


@app.command()
def worker() -> None:
    """Start the job worker (story 8.5.1)."""
    _not_ready("worker", "8.5.1")


@app.command()
def migrate() -> None:
    """Upgrade the database, then create the local user in local mode.

    Functional: Safe to run again. A failure prints the reason and exits with code 1.
    Technical: Holds a Postgres advisory lock, so two processes do not race.
    """
    from cerberus.platform.bootstrap import migrate_database
    from cerberus.platform.db.errors import MigrationFailedError

    try:
        settings = load_settings()
        configure_logging(settings, service="migrate")
        upgrade = asyncio.run(migrate_database(settings))
    except CerberusError as error:
        typer.echo(error.to_text(), err=True)
        raise typer.Exit(code=1) from None
    # Why: this is the CLI boundary; a traceback can show the database URL.
    except Exception as exc:  # noqa: BLE001
        error = MigrationFailedError(details={"reason": type(exc).__name__})
        typer.echo(error.to_text(), err=True)
        raise typer.Exit(code=1) from None
    typer.echo(f"The database is ready at revision {upgrade.revision_after}.")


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


@app.command()
def doctor() -> None:
    """Check that this machine can run Cerberus.

    Functional: Prints PASS or FAIL per check and exits 1 when any check fails.
    Technical: Checks the Python version, the config, and the app; later stories add checks.
    """
    ok = _check_config()
    if sys.version_info[:2] >= MIN_PYTHON:
        typer.echo(f"PASS The Python version is {sys.version.split()[0]}.")
    else:
        ok = False
        typer.echo(
            f"FAIL The Python version must be 3.14 or later. It is {sys.version.split()[0]}."
        )
    try:
        from cerberus.main import create_app

        create_app()
        typer.echo("PASS The API application loads.")
    # Why: doctor is a boundary; it must report any load failure instead of crashing.
    except Exception as exc:  # noqa: BLE001
        ok = False
        typer.echo(f"FAIL The API application does not load: {type(exc).__name__}.")
    if not ok:
        raise typer.Exit(code=1)
    typer.echo("All checks pass.")
