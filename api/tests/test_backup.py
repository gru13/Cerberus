"""Intent: Test backup and restore with the real Postgres tools."""

import asyncio
import shutil
import stat
import subprocess
import tarfile
from pathlib import Path
from typing import Any

import asyncpg
import pytest
from sqlalchemy.engine import make_url
from typer.testing import CliRunner

from backup_support import BLOBS, add_data, data_dir, files, leftovers, rows
from cerberus.cli import app
from cerberus.config import load_settings
from cerberus.platform.backup import create_backup, postgres_tools, restore_backup
from cerberus.platform.backup.errors import (
    BackupClientsError,
    BackupTargetNotEmptyError,
    BackupToolError,
)
from cerberus.platform.db import migrate
from database import run_sql, schema, table_names

pytestmark = pytest.mark.usefixtures("postgres_tools")

PASSWORD = "hunter2" + "-very-private"
ADD_ORG = "INSERT INTO orgs (id, slug, name) VALUES (gen_random_uuid(), 'second', 'Second')"


# :::hlp:::
def empty_target(url: str, monkeypatch: pytest.MonkeyPatch, directory: Path) -> None:
    run_sql(url, "DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
    monkeypatch.setenv("CERBERUS_DATA_DIR", str(directory))


# :::tst:::int:::
def test_round_trip_twice(
    migrated_database: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    add_data(migrated_database)
    before = (rows(migrated_database), schema(migrated_database), files())
    first = create_backup(load_settings(), tmp_path / "first.tar.gz")

    empty_target(migrated_database, monkeypatch, tmp_path / "other")
    result = restore_backup(load_settings(), first.path)

    assert (rows(migrated_database), schema(migrated_database), files()) == before
    assert (result.file_count, result.revision_after) == (len(BLOBS), "0001")
    assert leftovers() == []

    second = create_backup(load_settings())
    empty_target(migrated_database, monkeypatch, tmp_path / "third")
    restore_backup(load_settings(), second.path)

    assert (rows(migrated_database), schema(migrated_database), files()) == before
    owner = "SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = 'public'"
    assert run_sql(migrated_database, owner) == [("pg_database_owner",)]


def test_commands_keep_secrets_out(migrated_database: str, monkeypatch: pytest.MonkeyPatch) -> None:
    add_data(migrated_database)
    (data_dir() / "secret.key").write_text("never in a backup")
    # Why: a server with trust authentication accepts any password, so the URL gets one.
    url = make_url(migrated_database)
    secret = url.password or PASSWORD
    configured = url.set(password=secret).render_as_string(hide_password=False)
    monkeypatch.setenv("CERBERUS_DATABASE_URL", configured)
    commands: list[list[str]] = []
    real_run = subprocess.run

    # Why: the double takes the options of `subprocess.run` as they are.
    def record(arguments: list[str], **options: Any) -> subprocess.CompletedProcess[bytes]:  # noqa: ANN401
        commands.append(arguments)
        return real_run(arguments, **options)

    monkeypatch.setattr(subprocess, "run", record)
    runner = CliRunner()

    made = runner.invoke(app, ["backup"])
    [archive] = (data_dir() / "backups").iterdir()
    restored = runner.invoke(app, ["restore", archive.name, "--replace"])

    assert (made.exit_code, restored.exit_code) == (0, 0), made.output + restored.output
    assert f"The backup is in {archive}." in made.output
    assert "The backup does not hold secret.key." in made.output
    assert "backup.create" in made.output
    assert "The restore is complete. The database is at revision 0001." in restored.output
    assert [command[0] for command in commands] == ["pg_dump", "pg_restore", "psql"]
    assert secret not in made.output + restored.output + str(commands)
    assert (data_dir() / "secret.key").read_text() == "never in a backup"
    with tarfile.open(archive) as tar:
        names = tar.getnames()
    assert names == ["database.dump", *[f"files/{key}" for key in BLOBS], "manifest.json"]
    if stat.S_IMODE((data_dir() / "secret.key").stat().st_mode) != 0o777:
        assert stat.S_IMODE(archive.stat().st_mode) == 0o600
        assert stat.S_IMODE(archive.parent.stat().st_mode) == 0o700


def test_data_needs_replace(migrated_database: str, tmp_path: Path) -> None:
    archive = create_backup(load_settings(), tmp_path / "empty.tar.gz").path
    run_sql(migrated_database, ADD_ORG)

    with pytest.raises(BackupTargetNotEmptyError):
        restore_backup(load_settings(), archive)
    assert run_sql(migrated_database, "SELECT count(*) FROM orgs") == [(2,)]

    run_sql(migrated_database, "DELETE FROM orgs WHERE slug = 'second'")
    add_data(migrated_database)
    run_sql(migrated_database, "DELETE FROM settings")
    with pytest.raises(BackupTargetNotEmptyError):
        restore_backup(load_settings(), archive)

    run_sql(migrated_database, "CREATE TABLE later_story (v int)")
    run_sql(migrated_database, "INSERT INTO later_story VALUES (1)")
    shutil.rmtree(data_dir() / "runs")
    shutil.rmtree(data_dir() / "snapshots")
    with pytest.raises(BackupTargetNotEmptyError):
        restore_backup(load_settings(), archive)

    add_data(migrated_database)
    restore_backup(load_settings(), archive, replace=True)

    assert files() == {}
    assert "later_story" not in table_names(migrated_database)
    assert run_sql(migrated_database, "SELECT count(*) FROM settings") == [(0,)]


def test_failed_database_step_keeps_the_old_state(
    migrated_database: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    add_data(migrated_database)
    archive = create_backup(load_settings(), tmp_path / "one.tar.gz").path
    run_sql(migrated_database, ADD_ORG)
    (data_dir() / "runs" / "r1" / "diff.patch").write_bytes(b"newer")
    before = (rows(migrated_database), files())
    broken = shutil.copytree(postgres_tools.SQL_DIR, tmp_path / "sql")
    (broken / "reset_public.sql").write_text("SELECT 1 / 0;")
    monkeypatch.setattr(postgres_tools, "SQL_DIR", broken)

    with pytest.raises(BackupToolError) as caught:
        restore_backup(load_settings(), archive, replace=True)

    assert caught.value.details["tool"] == "psql"
    assert "division by zero" in Path(str(caught.value.details["error_file"])).read_text()
    assert (rows(migrated_database), files()) == before
    assert leftovers() == []


def test_older_backup_is_migrated(
    migrated_database: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    archive = create_backup(load_settings(), tmp_path / "old.tar.gz").path
    newer = shutil.copytree(migrate.MIGRATIONS_DIR, tmp_path / "migrations")
    revision = (newer / "py" / "0001_core_tables.py").read_text()
    revision = revision.replace('revision: str = "0001"', 'revision: str = "0002"')
    revision = revision.replace("down_revision: str | None = None", 'down_revision = "0001"')
    (newer / "py" / "0002_more.py").write_text(revision)
    (newer / "sql" / "up" / "0002_more.sql").write_text("CREATE TABLE more (v int);")
    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", newer)

    result = restore_backup(load_settings(), archive)

    assert (result.revision_backup, result.revision_after) == ("0001", "0002")
    assert "more" in table_names(migrated_database)


def test_connected_client_stops_the_restore(migrated_database: str, tmp_path: Path) -> None:
    archive = create_backup(load_settings(), tmp_path / "one.tar.gz").path
    loop = asyncio.new_event_loop()
    client = loop.run_until_complete(asyncpg.connect(migrated_database))
    try:
        with pytest.raises(BackupClientsError) as caught:
            restore_backup(load_settings(), archive)
    finally:
        loop.run_until_complete(client.close())
        loop.close()

    assert caught.value.details == {"clients": 1}
