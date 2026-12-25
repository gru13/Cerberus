"""Intent: Swap the blob directories without the loss of the old files."""

import os
import shutil
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from cerberus.platform.backup.archive import BLOB_ROOTS, FILES_PREFIX
from cerberus.platform.backup.errors import BackupFilesError, BackupInterruptedError

# Why: a work directory is in the data directory, so a rename stays on one file system.
WORK_PREFIX = ".restore-"
NEW_NAME = "new"
OLD_NAME = "old"


# ==================== HELPERS ====================


def has_files(data_dir: Path) -> bool:
    """Return True when a blob directory holds anything that is not a directory.

    Functional: Empty directories are not data. A link counts as data.
    Technical: `os.walk` stops at the first file or link.
    """
    for root in BLOB_ROOTS:
        top = data_dir / root
        if top.is_symlink() or top.is_file():
            return True
        for directory, names, files in os.walk(top):
            if files or any((Path(directory) / name).is_symlink() for name in names):
                return True
    return False


def _holds_old_files(work: Path) -> bool:
    """Return True when the work directory still holds old files."""
    old = work / OLD_NAME
    return old.is_dir() and any(old.iterdir())


def check_no_interrupted_restore(data_dir: Path) -> None:
    """Stop when a work directory still holds old files.

    Functional: A crash between the swap and the end never loses the old files silently.
    Technical: A finished restore renames `old` before it deletes, so only a crash or a
        failed move-back leaves entries in `old`.
    Errors: BackupInterruptedError; the details name the directory.
    """
    for work in sorted(data_dir.glob(f"{WORK_PREFIX}*")):
        if _holds_old_files(work):
            raise BackupInterruptedError(details={"directory": str(work)})


@contextmanager
def work_directory(data_dir: Path) -> Generator[Path]:
    """Give a private staging directory and remove it at the end.

    Functional: The directory stays only when it still holds old files.
    Technical: `mkdtemp` gives mode 0700.
    """
    work = Path(tempfile.mkdtemp(dir=data_dir, prefix=WORK_PREFIX))
    try:
        yield work
    finally:
        if not _holds_old_files(work):
            shutil.rmtree(work, ignore_errors=True)


def _move_back(undo: list[tuple[Path, Path]], work: Path) -> None:
    """Do the reverse renames of a swap, the last one first.

    Functional: The data directory gets its old blob directories again, also after a swap
        that stopped half way.
    Technical: A pair whose source is not present is for a rename that did not happen.
    Errors: BackupFilesError; the old files stay in the work directory.
    """
    try:
        for source, target in reversed(undo):
            if source.exists(follow_symlinks=False):
                os.rename(source, target)
    except OSError as exc:
        raise BackupFilesError(
            details={"reason": type(exc).__name__, "directory": str(work)}
        ) from exc


# ==================== CORE ====================


# :::srv:::write:::
# all or old
@contextmanager
def swapped_files(data_dir: Path, work: Path) -> Generator[None]:
    """Put the extracted blob directories in place during a block.

    Functional: When the block ends normally, the old files are deleted. When it raises, the
        old files come back.
    Technical: Four renames at most. Puts the reverse of each rename in `undo` before the
        rename, so a stop between the two loses nothing.
    Errors: BackupFilesError (a rename fails).
    """
    new, old = work / NEW_NAME / FILES_PREFIX, work / OLD_NAME
    undo: list[tuple[Path, Path]] = []  # (source, target) of each reverse rename.
    try:
        try:
            old.mkdir(mode=0o700)
            for root in BLOB_ROOTS:
                live = data_dir / root
                if live.exists(follow_symlinks=False):
                    undo.append((old / root, live))
                    os.rename(live, old / root)
                if (new / root).exists(follow_symlinks=False):
                    undo.append((live, new / root))
                    os.rename(new / root, live)
        except OSError as exc:
            raise BackupFilesError(details={"reason": type(exc).__name__}) from exc
        yield
        undo.clear()  # The new files stay, so there is nothing to undo.
    finally:
        _move_back(undo, work)
    # Why: the rename marks the old files as not needed before a delete that can stop.
    os.rename(old, work / "done")
