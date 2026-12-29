"""Intent: Check each thing that the API needs to serve requests.

Why: One `GET /_ping` needs no Docker library, so the standard library does it.
"""

import asyncio
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from cerberus.platform.constants import GB, KB
from cerberus.platform.db.session import CONNECT_ERRORS

# Why: one dev box may use 5 GB of disk (docs/initiatives/04-sandbox-runner.md).
FREE_BYTES_MIN = 5 * GB
PING_REQUEST = b"GET /_ping HTTP/1.1\r\nHost: docker\r\nConnection: close\r\n\r\n"
STATUS_LINE_BYTES_MAX = KB

# ==================== HELPERS ====================


def _write_probe(data_dir: Path) -> None:
    """Create one temporary file in the directory, then delete it."""
    with tempfile.NamedTemporaryFile(dir=data_dir, prefix=".ready-"):
        pass


async def _open_docker(docker_host: str) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Open a stream to a `unix://` or `tcp://` Docker host.

    Functional: The settings validate the form of the host before this call.
    Technical: The reader buffer limit bounds the length of one line.
    Limits: 1 KB for each line.
    Errors: OSError (no connection), ValueError (a host name that cannot be encoded).
    """
    parts = urlsplit(docker_host)
    if parts.scheme == "unix":
        return await asyncio.open_unix_connection(parts.path, limit=STATUS_LINE_BYTES_MAX)
    return await asyncio.open_connection(parts.hostname, parts.port, limit=STATUS_LINE_BYTES_MAX)


# ==================== CORE ====================


# :::srv:::read:::
async def check_database(engine: AsyncEngine) -> bool:
    """Return True when the database answers `SELECT 1`.

    Functional: A connect or query error gives False; the error text goes nowhere.
    Technical: Takes one pooled connection of the API engine. The caller sets the time limit.
    """
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except CONNECT_ERRORS:
        return False
    return True


# :::srv:::read:::
async def check_disk(data_dir: Path) -> bool:
    """Return True when at least 5 GB are free at the data directory.

    Functional: A missing or unreadable path gives False.
    Technical: Runs `shutil.disk_usage` (statvfs) in a thread.
    """
    try:
        usage = await asyncio.to_thread(shutil.disk_usage, data_dir)
    except OSError:
        return False
    return usage.free >= FREE_BYTES_MIN


# :::srv:::read:::
async def check_data_dir(data_dir: Path) -> bool:
    """Return True when the process can create a file in the data directory.

    Functional: A missing or read-only directory gives False. It does not create the directory.
    Technical: Creates and deletes a temporary file in a thread.
    """
    try:
        await asyncio.to_thread(_write_probe, data_dir)
    except OSError:
        return False
    return True


# :::srv:::read:::
async def check_docker(docker_host: str) -> bool:
    """Return True when `GET /_ping` gives status 200.

    Functional: No connection, a bad reply, or a different status gives False.
    Technical: Sends HTTP/1.1 over a stream, reads only the status line, then closes.
    Limits: 1 KB for the status line. The caller sets the time limit.
    """
    try:
        reader, writer = await _open_docker(docker_host)
        try:
            writer.write(PING_REQUEST)
            await writer.drain()
            status_line = await reader.readline()
        finally:
            writer.close()
    except OSError, ValueError:
        return False
    words = status_line.split(maxsplit=2)
    return len(words) >= 2 and words[0].startswith(b"HTTP/1.") and words[1] == b"200"
