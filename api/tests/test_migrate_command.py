"""Intent: Test the `cerberus migrate` command."""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import create_async_engine
from typer.testing import CliRunner

from cerberus.cli import app
from cerberus.config import load_settings
from cerberus.platform.db import migrate
from cerberus.platform.db.engine import async_url
from database import run_sql, schema, table_names

CLI = [str(Path(sys.executable).with_name("cerberus")), "migrate"]
PASSWORD = "hunter2" + "-very-private"
TABLES = {
    "alembic_version",
    "memberships",
    "orgs",
    "project_versions",
    "projects",
    "settings",
    "users",
}


def test_parallel_runs_are_safe(empty_database: str) -> None:
    env = os.environ | {"CERBERUS_DATABASE_URL": empty_database}
    processes = [
        # Why: the command is this environment's own `cerberus` script with a fixed argument.
        subprocess.Popen(CLI, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)  # noqa: S603
        for _ in range(3)
    ]
    results = [(process.communicate(timeout=60), process.returncode) for process in processes]

    assert [code for _, code in results] == [0, 0, 0], results
    lines = [line for (out, _), _ in results for line in out.splitlines() if line.startswith("{")]
    events = [json.loads(line)["event"] for line in lines]
    assert events.count("db.migrate") == 3
    assert events.count("db.seed") == 1
    assert table_names(empty_database) == TABLES
    assert run_sql(empty_database, "SELECT count(*) FROM memberships") == [(1,)]


def test_second_run_changes_nothing(empty_database: str) -> None:
    runner = CliRunner()
    first = runner.invoke(app, ["migrate"])
    query = "SELECT id, updated_at FROM users UNION ALL SELECT id, updated_at FROM memberships"
    before = (schema(empty_database), run_sql(empty_database, query))

    second = runner.invoke(app, ["migrate"])

    assert (first.exit_code, second.exit_code) == (0, 0)
    assert "from=None to=0002" in first.output
    assert "from=0002 to=0002" in second.output
    assert "db.seed" not in second.output
    assert (schema(empty_database), run_sql(empty_database, query)) == before


def test_run_waits_for_the_lock_with_a_limit(
    empty_database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(migrate, "LOCK_TIMEOUT_MS", 200)
    holder = create_async_engine(async_url(load_settings().database_url))

    async def main() -> None:
        async with holder.connect() as connection:
            await connection.exec_driver_sql(f"SELECT pg_advisory_lock({migrate.LOCK_KEY})")
            async with migrate.upgraded_database(load_settings()):
                pytest.fail("The upgrade ignores the lock.")

    async def main_then_close() -> None:
        try:
            await main()
        finally:
            await holder.dispose()

    with pytest.raises(migrate.MigrationFailedError) as caught:
        asyncio.run(main_then_close())

    assert caught.value.details == {"reason": "LockNotAvailableError"}
    assert table_names(empty_database) == set()


def test_failed_migration_exits_cleanly(empty_database: str) -> None:
    run_sql(empty_database, "CREATE TABLE orgs (v int)")

    result = CliRunner().invoke(app, ["migrate"])

    assert result.exit_code == 1
    assert "The database migration fails. (database.migration.failed)" in result.stderr
    assert "db.migrate.fail" in result.stdout
    assert "Traceback" not in result.output


def test_down_database_exits_without_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    url = f"postgresql://cerberus:{PASSWORD}@127.0.0.1:1/cerberus"
    monkeypatch.setenv("CERBERUS_DATABASE_URL", url)

    result = CliRunner().invoke(app, ["migrate"])

    assert result.exit_code == 1
    assert "The database is not available. (database.unavailable)" in result.stderr
    assert "Traceback" not in result.output
    assert PASSWORD not in result.output


def test_bad_url_option_is_logged(monkeypatch: pytest.MonkeyPatch) -> None:
    url = f"postgresql://cerberus:{PASSWORD}@127.0.0.1:1/c?prepared_statement_cache_size=x"
    monkeypatch.setenv("CERBERUS_DATABASE_URL", url)

    result = CliRunner().invoke(app, ["migrate"])

    assert result.exit_code == 1
    assert "database.unavailable" in result.stderr
    assert "db.migrate.fail" in result.stdout
    assert PASSWORD not in result.output


def test_missing_migrations_directory_is_clear(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", tmp_path / "none")

    result = CliRunner().invoke(app, ["migrate"])

    assert result.exit_code == 1
    assert "database.migrations.missing" in result.stderr
