"""Intent: Store blobs of bytes under a key."""

import asyncio
import os
import re
import stat
import tempfile
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Protocol, runtime_checkable

from cerberus.platform.constants import MB
from cerberus.platform.errors import (
    BlobKeyError,
    BlobNotFoundError,
    BlobStoreError,
    BlobTooLargeError,
)

BLOB_BYTES_MAX = 16 * MB
KEY_CHARS_MAX = 512
SEGMENT_CHARS_MAX = 128
# Why: a key cannot leave these two directories, so it cannot reach logs/ or the secret key.
# No segment starts with a dot, so a key cannot collide with a temporary file.
KEY_PATTERN = re.compile(r"(runs|snapshots)(/[A-Za-z0-9_-][A-Za-z0-9._-]*)+")


# ==================== INTERFACES ====================


@runtime_checkable
class BlobStore(Protocol):
    """Keep blobs under keys; LocalFolder and the parked ObjectStorage keep this contract.

    Invariants: Every method checks the key with `check_key`. A reader sees a whole blob or
        none. A caller does not use one key as the directory of a different key.
    Errors: BlobKeyError (every method), BlobStoreError (the storage fails).
    """

    async def put(self, key: str, data: bytes) -> None:
        """Store the blob and replace a blob that the key already holds.

        Errors: BlobTooLargeError (more than BLOB_BYTES_MAX).
        """
        ...

    async def get(self, key: str) -> bytes:
        """Return the bytes of the blob.

        Errors: BlobNotFoundError (no blob), BlobTooLargeError (more than BLOB_BYTES_MAX).
        """
        ...

    async def exists(self, key: str) -> bool:
        """Return True when the key holds a blob."""
        ...

    async def delete(self, key: str) -> None:
        """Remove the blob; an absent blob is not an error."""
        ...


# ==================== HELPERS ====================


# whole file or nothing
def _write(root: Path, key: str, data: bytes) -> None:
    """Write the blob to a temporary file, then move it to its key.

    Functional: A reader never sees a part of a blob. A failure keeps the old blob.
    Technical: Makes each directory with mode 0700 (mkstemp gives 0600), then `os.replace`.
    """
    *parents, name = key.split("/")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory = root
    for parent in parents:
        directory /= parent
        directory.mkdir(mode=0o700, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=directory, prefix=".blob-")
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(data)
        os.replace(temporary, directory / name)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _read(path: Path) -> bytes:
    """Return the bytes of one blob file.

    Functional: A missing file or a directory is not a blob.
    Technical: Takes the size from the open file before the read.
    Limits: BLOB_BYTES_MAX bytes.
    Errors: BlobNotFoundError, BlobTooLargeError.
    """
    try:
        with path.open("rb") as file:
            if os.fstat(file.fileno()).st_size > BLOB_BYTES_MAX:
                raise BlobTooLargeError
            return file.read()
    except (FileNotFoundError, IsADirectoryError) as exc:
        raise BlobNotFoundError from exc


def _is_blob(path: Path) -> bool:
    """Return True when a regular file is at the path.

    Functional: A missing path gives False; a different stat error goes to the caller.
    Technical: One `stat` call, because `Path.is_file` hides some errors.
    """
    try:
        return stat.S_ISREG(path.stat().st_mode)
    except FileNotFoundError:
        return False


def _remove(path: Path) -> None:
    """Delete the blob file, if there is one.

    Functional: A missing file or a directory is not a blob, so nothing happens.
    Technical: One `unlink` call; empty directories stay.
    """
    try:
        path.unlink(missing_ok=True)
    except IsADirectoryError:
        return


# off the event loop
async def _in_thread[T](work: Callable[[], T]) -> T:
    """Run disk work in a thread and give disk errors a Cerberus class.

    Functional: The caller gets the result of the work.
    Technical: `asyncio.to_thread` keeps the event loop free.
    Errors: BlobStoreError (any OSError); the details hold only its class name.
    """
    try:
        return await asyncio.to_thread(work)
    except OSError as exc:
        raise BlobStoreError(details={"reason": type(exc).__name__}) from exc


# ==================== CORE ====================


# :::bl:::
# stays in two directories
def check_key(key: str) -> str:
    """Return the key when it follows the key rule.

    Functional: A key is `runs` or `snapshots`, then one or more names, separated by `/`.
    Technical: A full match of one pattern, so a trailing newline fails.
    Limits: 512 characters for each key, 128 for each segment.
    Errors: BlobKeyError (bad form or length). The details do not hold the key.
    """
    if len(key) > KEY_CHARS_MAX:
        raise BlobKeyError(details={"reason": "length"})
    if KEY_PATTERN.fullmatch(key) is None:
        raise BlobKeyError(details={"reason": "form"})
    if any(len(segment) > SEGMENT_CHARS_MAX for segment in key.split("/")):
        raise BlobKeyError(details={"reason": "length"})
    return key


# :::prv:::
class LocalFolder:
    """Keep each blob in a file at `root/key`.

    Functional: Directories that the store makes have mode 0700; blob files have mode 0600.
    TODO(#234): the write is atomic but not durable after a power loss; story 8.8.1 adds that.
    """

    def __init__(self, root: Path) -> None:
        """Keep the root directory; the first `put` makes it."""
        self.root = root

    async def put(self, key: str, data: bytes) -> None:
        """Store the blob and replace a blob that the key already holds.

        Functional: A failure keeps the old blob.
        Technical: Checks the key and size before any disk work.
        Errors: BlobKeyError, BlobTooLargeError, BlobStoreError.
        """
        check_key(key)
        if len(data) > BLOB_BYTES_MAX:
            raise BlobTooLargeError
        await _in_thread(partial(_write, self.root, key, data))

    async def get(self, key: str) -> bytes:
        """Return the bytes of the blob."""
        return await _in_thread(partial(_read, self.root / check_key(key)))

    async def exists(self, key: str) -> bool:
        """Return True when the key holds a blob."""
        return await _in_thread(partial(_is_blob, self.root / check_key(key)))

    async def delete(self, key: str) -> None:
        """Remove the blob; an absent blob is not an error."""
        await _in_thread(partial(_remove, self.root / check_key(key)))
