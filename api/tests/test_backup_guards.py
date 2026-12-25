"""Intent: Test that backup and restore stop before they change anything."""

import os
import shutil
import tarfile
from itertools import count
from pathlib import Path

import pytest
from pydantic import SecretStr
from typer.testing import CliRunner

from backup_support import (
    add_data,
    archive_with,
    data_dir,
    files,
    leftovers,
    manifest,
    rows,
    write_tar,
)
from cerberus.cli import app
from cerberus.config import Settings, load_settings
from cerberus.platform.backup import create_backup, errors, postgres_tools, restore_backup
from cerberus.platform.backup.postgres_tools import pg_target, run_tool, without_pg_environment
from cerberus.platform.backup.staging import swapped_files

PASSWORD = "p@ss" + ":/%word"
DUMP = ("database.dump", b"dump")
BLOB = ("runs/r1/a", b"abc")


# :::hlp:::
def link_member(name: str) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type, info.linkname = tarfile.SYMTYPE, "/etc/passwd"
    return info


def cut_end(path: Path, size: int, tail: bytes = b"") -> Path:
    data = archive_with(path, BLOB).read_bytes()
    path.write_bytes(data[:-size] + tail)
    return path


def text_file(path: Path) -> Path:
    path.write_bytes(b"text")
    return path


CORRUPT = {
    "truncated": lambda p: cut_end(p, 12),
    "bad_gzip_checksum": lambda p: cut_end(p, 8, b"\0" * 8),
    "not_an_archive": text_file,
    "no_manifest": lambda p: write_tar(p, [DUMP]),
    "manifest_not_last": lambda p: write_tar(p, [("manifest.json", manifest(b"dump", [])), DUMP]),
    "no_dump": lambda p: write_tar(p, [("manifest.json", manifest(b"dump", []))]),
    "wrong_checksum": lambda p: archive_with(p, BLOB, dump_sha256="0" * 64),
    "wrong_count": lambda p: archive_with(p, BLOB, file_count=2),
    "wrong_bytes": lambda p: archive_with(p, BLOB, file_bytes=4),
    "extra_field": lambda p: archive_with(p, surprise=1),
    "parent_path": lambda p: archive_with(p, ("runs/../secret.key", b"x")),
    "absolute_path": lambda p: write_tar(p, [("/elsewhere/x", b"x"), DUMP]),
    "unknown_member": lambda p: write_tar(p, [("secret.key", b"x"), DUMP]),
    "duplicate": lambda p: archive_with(p, BLOB, BLOB),
    "link": lambda p: write_tar(p, [DUMP], link_member("files/runs/link")),
}


# :::tst:::int:::
@pytest.mark.parametrize("case", CORRUPT)
def test_corrupt_archive_changes_nothing(migrated_database: str, tmp_path: Path, case: str) -> None:
    add_data(migrated_database)
    before = (rows(migrated_database), files())
    archive = CORRUPT[case](tmp_path / "bad.tar.gz")

    with pytest.raises(errors.BackupArchiveError):
        restore_backup(load_settings(), archive, replace=True)

    assert (rows(migrated_database), files()) == before
    assert leftovers() == []


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"format": 2, "new_field": 1}, errors.BackupFormatError),
        ({"database_revision": "9999"}, errors.BackupNewerError),
    ],
)
def test_newer_backup_is_refused(
    migrated_database: str,
    tmp_path: Path,
    changes: dict[str, object],
    error: type[errors.BackupError],
) -> None:
    archive = archive_with(tmp_path / "new.tar.gz", **changes)

    with pytest.raises(error):
        restore_backup(load_settings(), archive, replace=True)

    assert leftovers() == []


def test_a_bad_dump_changes_nothing(
    migrated_database: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    add_data(migrated_database)
    before = (rows(migrated_database), files())

    def fail(*_: object, **__: object) -> None:
        raise errors.BackupToolError(details={"tool": "pg_restore"})

    monkeypatch.setattr(postgres_tools, "run_tool", fail)
    with pytest.raises(errors.BackupToolError):
        restore_backup(load_settings(), archive_with(tmp_path / "a.tar.gz"), replace=True)

    assert (rows(migrated_database), files()) == before
    assert leftovers() == []


def test_full_disk_is_refused(
    migrated_database: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    usage = shutil.disk_usage(tmp_path)._replace(free=1)
    monkeypatch.setattr(shutil, "disk_usage", lambda _: usage)

    with pytest.raises(errors.BackupSpaceError):
        restore_backup(load_settings(), archive_with(tmp_path / "a.tar.gz"))


def test_files_alone_count_as_data(migrated_database: str, tmp_path: Path) -> None:
    (data_dir() / "snapshots").mkdir(parents=True)
    (data_dir() / "snapshots" / "stray").write_bytes(b"x")

    with pytest.raises(errors.BackupTargetNotEmptyError):
        restore_backup(load_settings(), archive_with(tmp_path / "a.tar.gz"))


def test_interrupted_restore_stops_both_commands(tmp_path: Path) -> None:
    old = data_dir() / ".restore-abc" / "old" / "runs"
    old.mkdir(parents=True)

    with pytest.raises(errors.BackupInterruptedError) as caught:
        create_backup(load_settings(), tmp_path / "a.tar.gz")
    with pytest.raises(errors.BackupInterruptedError):
        restore_backup(load_settings(), archive_with(tmp_path / "b.tar.gz"), replace=True)

    assert caught.value.details == {"directory": str(old.parents[1])}
    assert old.is_dir()


def test_existing_output_stays(tmp_path: Path) -> None:
    output = tmp_path / "old.tar.gz"
    output.write_bytes(b"keep")

    with pytest.raises(errors.BackupExistsError):
        create_backup(load_settings(), output)

    assert output.read_bytes() == b"keep"


def test_database_without_schema_is_refused(empty_database: str, tmp_path: Path) -> None:
    with pytest.raises(errors.BackupNotMigratedError):
        create_backup(load_settings(), tmp_path / "a.tar.gz")


def test_missing_tool_leaves_no_file(
    migrated_database: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "none"))
    output = tmp_path / "out" / "a.tar.gz"

    with pytest.raises(errors.BackupToolMissingError) as caught:
        create_backup(load_settings(), output)

    assert caught.value.details == {"tool": "pg_dump"}
    assert list(output.parent.iterdir()) == []


@pytest.mark.usefixtures("postgres_tools")
def test_linked_blob_directory_is_refused(migrated_database: str, tmp_path: Path) -> None:
    data_dir().mkdir(exist_ok=True)
    (data_dir() / "runs").symlink_to(tmp_path)

    with pytest.raises(errors.BackupFilesError):
        create_backup(load_settings(), tmp_path / "out" / "a.tar.gz")


def test_missing_file_exits_cleanly() -> None:
    result = CliRunner().invoke(app, ["restore", "none.tar.gz"])

    assert result.exit_code == 1
    assert f"({errors.BackupNotFoundError.code})" in result.stderr
    assert "backup.restore.fail" in result.stdout
    assert "Traceback" not in result.output


# :::tst:::unit:::
def test_swap_without_old_directory_moves_back(tmp_path: Path) -> None:
    work = tmp_path / "work"
    (work / "new" / "files" / "runs").mkdir(parents=True)
    (tmp_path / "snapshots").mkdir()
    (tmp_path / "snapshots" / "old").write_bytes(b"old")

    with pytest.raises(errors.BackupToolError), swapped_files(tmp_path, work):
        assert (tmp_path / "runs").is_dir()
        assert not (tmp_path / "snapshots").exists()
        raise errors.BackupToolError

    assert not (tmp_path / "runs").exists()
    assert (tmp_path / "snapshots" / "old").read_bytes() == b"old"


@pytest.mark.parametrize("failing_call", [1, 2, 3, 4])
def test_failed_rename_keeps_the_old_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failing_call: int
) -> None:
    work, roots = tmp_path / "work", ("runs", "snapshots")
    for top, content in ((tmp_path, "old"), (work / "new" / "files", "new")):
        for root in roots:
            (top / root).mkdir(parents=True)
            (top / root / content).write_text(content)
    calls, rename = count(1), os.rename

    def fail_one_call(source: Path, target: Path) -> None:
        if next(calls) == failing_call:
            raise OSError
        rename(source, target)

    monkeypatch.setattr(os, "rename", fail_one_call)
    with pytest.raises(errors.BackupFilesError), swapped_files(tmp_path, work):
        pytest.fail("The block must not run.")

    for root in roots:
        assert [(p.name, p.read_text()) for p in (tmp_path / root).iterdir()] == [("old", "old")]
    assert list((work / "old").iterdir()) == []


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "postgresql://u%40x:p%40ss%3A%2F%25word@db:5433/d%20b?sslmode=require",
            {"PGUSER": "u@x", "PGHOST": "db", "PGPORT": "5433", "PGSSLMODE": "require"},
        ),
        (
            "postgresql://u@/db?host=/var/run/postgresql&ssl=disable",
            {"PGUSER": "u", "PGHOST": "/var/run/postgresql", "PGSSLMODE": "disable"},
        ),
    ],
)
def test_url_becomes_variables(url: str, expected: dict[str, str]) -> None:
    target = pg_target(Settings(database_url=SecretStr(url)))

    assert expected.items() <= target.variables.items()
    assert PASSWORD not in str(target.variables) + repr(target)
    password = target.password.get_secret_value() if target.password else None
    assert password == (PASSWORD if ":p" in url else None)


def test_tools_ignore_the_variables_of_the_user(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PGHOSTADDR", "10.0.0.1")
    monkeypatch.setenv("PGPASSWORD", "from the user")
    target = pg_target(load_settings())

    with without_pg_environment(), data_dir().with_name("env.txt").open("wb") as sink:
        assert "PGHOSTADDR" not in os.environ
        run_tool(target, ["env"], source=None, sink=sink)

    output = data_dir().with_name("env.txt").read_text()
    assert "PGHOSTADDR" not in output
    assert "PGPASSWORD" not in output
    assert "PGHOST=127.0.0.1" in output
    assert os.environ["PGHOSTADDR"] == "10.0.0.1"


def test_tool_error_hides_the_tool_text(monkeypatch: pytest.MonkeyPatch) -> None:
    url = "postgresql://u:p%40ss%3A%2F%25word@h/db"
    target = pg_target(Settings(database_url=SecretStr(url)))
    script = 'echo "password authentication failed row-data $PGPASSWORD" >&2; exit 2'

    with pytest.raises(errors.BackupToolError) as caught:
        run_tool(target, ["sh", "-c", script], source=None, sink=None)

    text = caught.value.to_text()
    assert "The server rejects the password." in text
    assert "row-data" not in text
    assert PASSWORD not in text
    assert target.error_file.read_text() == "password authentication failed row-data [redacted]\n"


def test_slow_tool_stops_at_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(postgres_tools, "TOOL_TIMEOUT_S", 0.1)

    with pytest.raises(errors.BackupToolTimeoutError) as caught:
        run_tool(pg_target(load_settings()), ["sleep", "5"], source=None, sink=None)

    assert caught.value.details == {"tool": "sleep", "limit_s": 0.1}
