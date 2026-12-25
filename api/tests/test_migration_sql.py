"""Intent: Test the SQL files of the migrations."""

import asyncio
import shutil
from pathlib import Path

import pytest
from alembic import command
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from cerberus.config import load_settings
from cerberus.platform.bootstrap import migrate_database
from cerberus.platform.db import Base, migrate
from cerberus.platform.db.engine import async_url
from cerberus.platform.db.errors import (
    MigrationFailedError,
    MigrationOfflineError,
    MigrationSqlFileError,
)
from cerberus.platform.db.sql_file import run_sql_file
from cerberus.projects import models as _project_models  # noqa: F401
from database import run_sql, schema, table_names

HALF_BAD_SQL = "CREATE TABLE half_made (v int);\nSELECT 1 / 0;\n"
NAME = "0003_second_step"


@pytest.fixture
def migrations_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return a copy of the migrations directory that a test can change."""
    copy = tmp_path / "migrations"
    shutil.copytree(migrate.MIGRATIONS_DIR, copy, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", copy)
    return copy


def add_revision(directory: Path, up_sql: str | None) -> None:
    command.revision(migrate.alembic_config(), message="second step", rev_id="0003")
    (directory / "sql" / "down" / f"{NAME}.sql").write_text("DROP TABLE half_made;\n")
    if up_sql is not None:
        (directory / "sql" / "up" / f"{NAME}.sql").write_text(up_sql)


def test_py_up_and_down_files_pair() -> None:
    root = migrate.MIGRATIONS_DIR
    revisions = {path.stem: path for path in (root / "py").glob("*.py")}
    up = {path.stem: path for path in (root / "sql" / "up").glob("*.sql")}
    down = {path.stem: path for path in (root / "sql" / "down").glob("*.sql")}

    assert revisions
    assert set(revisions) == set(up) == set(down)
    assert set((root / "sql").rglob("*.sql")) == {*up.values(), *down.values()}
    for path in revisions.values():
        source = path.read_text(encoding="utf-8")
        assert 'run_sql_file(__file__, "up")' in source
        assert 'run_sql_file(__file__, "down")' in source
    for path in (*up.values(), *down.values()):
        lines = path.read_text(encoding="utf-8").splitlines()
        assert lines[0].startswith("-- Intent: ")
        assert any(line.strip() and not line.startswith("--") for line in lines)
        assert not {"BEGIN;", "COMMIT;"} & {line.strip().upper() for line in lines}


def test_new_revision_goes_to_py(migrations_copy: Path) -> None:
    command.revision(migrate.alembic_config(), message="second step", rev_id="0003")

    source = (migrations_copy / "py" / f"{NAME}.py").read_text(encoding="utf-8")
    assert 'run_sql_file(__file__, "up")' in source
    assert 'run_sql_file(__file__, "down")' in source


@pytest.mark.parametrize("applied_first", [False, True])
def test_failing_file_leaves_no_trace(
    empty_database: str, request: pytest.FixtureRequest, applied_first: bool
) -> None:
    if applied_first:
        asyncio.run(migrate_database(load_settings()))
    before = table_names(empty_database)
    add_revision(request.getfixturevalue("migrations_copy"), HALF_BAD_SQL)

    with pytest.raises(MigrationFailedError) as caught:
        asyncio.run(migrate_database(load_settings()))

    assert caught.value.details == {"reason": "DivisionByZeroError", "file": f"up/{NAME}.sql"}
    assert table_names(empty_database) == before
    if applied_first:
        assert run_sql(empty_database, "SELECT version_num FROM alembic_version") == [("0002",)]


@pytest.mark.parametrize("up_sql", [None, "", "-- Intent: Nothing.\n\n"])
def test_missing_or_empty_file_fails(
    empty_database: str, migrations_copy: Path, up_sql: str | None
) -> None:
    add_revision(migrations_copy, up_sql)

    with pytest.raises(MigrationSqlFileError) as caught:
        asyncio.run(migrate_database(load_settings()))

    assert caught.value.details["file"] == f"up/{NAME}.sql"
    assert table_names(empty_database) == set()


def test_file_is_in_the_transaction_without_earlier_statements(
    empty_database: str, migrations_copy: Path
) -> None:
    (migrations_copy / "sql" / "up" / "one.sql").write_text("CREATE TABLE half_made (v int);\n")

    def run_then_roll_back(connection: Connection) -> None:
        with connection.begin() as transaction:
            with Operations.context(MigrationContext.configure(connection)):
                run_sql_file("one.py", "up")
            transaction.rollback()

    async def main() -> None:
        engine = create_async_engine(async_url(load_settings().database_url))
        try:
            async with engine.connect() as connection:
                await connection.run_sync(run_then_roll_back)
        finally:
            await engine.dispose()

    asyncio.run(main())

    assert table_names(empty_database) == set()


def test_offline_mode_is_refused(empty_database: str) -> None:
    with pytest.raises(MigrationOfflineError):
        command.upgrade(migrate.alembic_config(), "head", sql=True)


def test_migrated_schema_equals_the_model_schema(empty_database: str) -> None:
    async def create_from_models() -> None:
        engine = create_async_engine(async_url(load_settings().database_url))
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
        finally:
            await engine.dispose()

    def without_version_table() -> list[set[tuple[object, ...]]]:
        return [
            {row for row in rows if "alembic_version" not in str(row[0])}
            for rows in schema(empty_database)[:3]
        ]

    asyncio.run(create_from_models())
    # Why: `schema` also reads this table.
    run_sql(empty_database, "CREATE TABLE alembic_version (version_num text)")
    from_models = without_version_table()
    run_sql(empty_database, "DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
    asyncio.run(migrate_database(load_settings()))

    assert without_version_table() == from_models
    assert any("ck_memberships_roles_valid" in row for row in from_models[1])
