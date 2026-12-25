"""Intent: Give the backup tests their data, their archives, and the Postgres tools."""

import asyncio
import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

from cerberus.config import load_settings
from cerberus.platform.blobs import LocalFolder
from database import run_sql

POSTGRES_MAJOR = 18
BLOBS = {"runs/r1/diff.patch": b"first\x00\n", "snapshots/s1/a/b.txt": b"second"}
ROW_QUERY = (
    "SELECT 'org', id::text, slug FROM orgs UNION ALL "
    "SELECT 'user', id::text, handle FROM users UNION ALL "
    "SELECT 'setting', key, value::text FROM settings ORDER BY 1, 2"
)
ADD_SETTING = (
    "INSERT INTO settings (id, org_id, user_id, key, value) "
    "SELECT gen_random_uuid(), org_id, user_id, 'theme', '\"dark ü; CREATE SCHEMA public;\"' "
    "FROM memberships"
)

type Member = tuple[str, bytes]


# :::tst:::hlp:::
def _missing_tool() -> str | None:
    for tool in ("pg_dump", "pg_restore", "psql"):
        if shutil.which(tool) is None:
            return f"{tool} is not on PATH."
        done = subprocess.run([tool, "--version"], capture_output=True, text=True, check=False)  # noqa: S603
        if f" {POSTGRES_MAJOR}." not in done.stdout:
            return f"{tool} is not version {POSTGRES_MAJOR}."
    return None


@pytest.fixture(scope="session")
def postgres_tools() -> None:
    reason = _missing_tool()
    if reason is None:
        return
    if os.environ.get("CI"):
        pytest.fail(reason)
    pytest.skip(reason)


def data_dir() -> Path:
    return load_settings().data_dir


def rows(url: str) -> list[tuple[object, ...]]:
    return run_sql(url, ROW_QUERY)


def add_data(url: str) -> None:
    run_sql(url, ADD_SETTING)
    store = LocalFolder(data_dir())
    for key, content in BLOBS.items():
        asyncio.run(store.put(key, content))


def files() -> dict[str, bytes]:
    root = data_dir()
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for top in ("runs", "snapshots")
        for path in (root / top).rglob("*")
        if path.is_file()
    }


def leftovers() -> list[str]:
    return [path.name for path in data_dir().rglob(".*") if path.name.startswith(".")]


def manifest(dump: bytes, members: list[Member], **changes: object) -> bytes:
    values = {
        "format": 1,
        "created_at": datetime.now(UTC).isoformat(),
        "cerberus_version": "0.1.0",
        "database_revision": "0001",
        "file_count": len(members),
        "file_bytes": sum(len(content) for _, content in members),
        "dump_sha256": hashlib.sha256(dump).hexdigest(),
    }
    return json.dumps(values | changes).encode()


def write_tar(path: Path, members: list[Member], extra: tarfile.TarInfo | None = None) -> Path:
    with tarfile.open(path, "w:gz") as archive:
        if extra is not None:
            archive.addfile(extra)
        for name, content in members:
            info = tarfile.TarInfo(name)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    return path


def archive_with(path: Path, *files_: Member, **changes: object) -> Path:
    dump = b"not a real dump"
    listed = list(files_)
    members = [("database.dump", dump), *[(f"files/{name}", data) for name, data in listed]]
    return write_tar(path, [*members, ("manifest.json", manifest(dump, listed, **changes))])
