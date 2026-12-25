"""Intent: Test the `cerberus` command line interface."""

from typer.testing import CliRunner

from cerberus import __version__
from cerberus.cli import app

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["--version"])

    assert result.exit_code == 0
    assert result.output.strip() == f"cerberus {__version__}"


def test_doctor_passes() -> None:
    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 0
    assert "All checks pass." in result.output


def test_worker_placeholder_fails_clearly() -> None:
    result = runner.invoke(app, ["worker"])

    assert result.exit_code == 1
    assert "Story 8.5.1 adds it." in result.output


def test_no_args_shows_help() -> None:
    result = runner.invoke(app, [])

    assert "api" in result.output
    assert "doctor" in result.output
