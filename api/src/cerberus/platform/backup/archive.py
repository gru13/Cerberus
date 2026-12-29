"""Intent: Handle the tar file of one backup."""

import gzip
import hashlib
import io
import json
import os
import stat
import tarfile
import zlib
from pathlib import Path
from typing import IO

from pydantic import ValidationError

from cerberus.platform.backup.errors import BackupArchiveError, BackupFilesError, BackupFormatError
from cerberus.platform.backup.schemas import FORMAT_VERSION, ArchiveContent, Manifest
from cerberus.platform.blobs import check_key
from cerberus.platform.constants import KB, MB
from cerberus.platform.errors import BlobKeyError

# Why: these are the two roots that the blob key rule permits.
BLOB_ROOTS = ("runs", "snapshots")
TEMPORARY_PREFIX = ".blob-"
DUMP_NAME = "database.dump"
MANIFEST_NAME = "manifest.json"
FILES_PREFIX = "files/"
MANIFEST_BYTES_MAX = 64 * KB
MEMBER_COUNT_MAX = 1_000_000
CHUNK_BYTES = MB


# ==================== HELPERS ====================


def _is_blob_key(key: str) -> bool:
    """Return True when the key follows the blob key rule.

    Functional: A yes or no form of `check_key`.
    Technical: Catches only its BlobKeyError.
    """
    try:
        check_key(key)
    except BlobKeyError:
        return False
    return True


def list_blobs(data_dir: Path) -> tuple[list[str], int]:
    """Return the keys of all blob files, and the number of files that are not blobs.

    Functional: Skips temporary files of the store. Never follows a link.
    Technical: `os.walk` without links, then `lstat` for each name.
    Errors: BackupFilesError (a root is a link, or a directory cannot be read).
    """
    keys: list[str] = []
    skipped = 0

    def fail(error: OSError) -> None:
        """Stop the walk, because a backup must not lose a directory."""
        raise BackupFilesError(details={"reason": type(error).__name__}) from error

    for root in BLOB_ROOTS:
        top = data_dir / root
        if top.is_symlink():
            raise BackupFilesError(details={"reason": "A blob directory is a link."})
        if not top.exists():
            continue
        for directory, names, files in os.walk(top, onerror=fail):
            links = [name for name in names if (Path(directory) / name).is_symlink()]
            skipped += len(links)
            for name in files:
                if name.startswith(TEMPORARY_PREFIX):
                    continue
                path = Path(directory) / name
                key = path.relative_to(data_dir).as_posix()
                if stat.S_ISREG(path.lstat().st_mode) and _is_blob_key(key):
                    keys.append(key)
                else:
                    skipped += 1
    return sorted(keys), skipped


def _add_file(archive: tarfile.TarFile, name: str, path: Path) -> int | None:
    """Add one regular file and return its size, or None when it is gone.

    Functional: A blob that a delete removes during the backup is left out.
    Technical: Opens without following a link and takes the size from the open file.
    """
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    with os.fdopen(descriptor, "rb") as file:
        info = tarfile.TarInfo(name)
        info.size = os.fstat(file.fileno()).st_size
        info.mode = 0o600
        archive.addfile(info, file)
    return info.size


def sha256_of(path: Path) -> str:
    """Return the SHA-256 of a file as hex text."""
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _copy_member(source: IO[bytes], target: Path | None) -> str:
    """Read one member to its end, optionally into a new file, and return its SHA-256.

    Functional: A file of the staging directory is private and never replaces a file.
    Technical: Copies in chunks of 1 MB; parents get mode 0700.
    """
    digest = hashlib.sha256()
    if target is None:
        descriptor = os.open(os.devnull, os.O_WRONLY)
    else:
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as sink:
        while chunk := source.read(CHUNK_BYTES):
            digest.update(chunk)
            sink.write(chunk)
    return digest.hexdigest()


def _parse_manifest(data: bytes) -> Manifest:
    """Return the manifest of an archive.

    Functional: An unknown format gives its own error, also when its fields differ.
    Technical: Reads `format` first, then validates the whole model.
    Errors: BackupFormatError, BackupArchiveError (not a manifest).
    """
    try:
        raw = json.loads(data)
        if isinstance(raw, dict) and raw.get("format") not in (None, FORMAT_VERSION):
            raise BackupFormatError(details={"expected": FORMAT_VERSION})
        return Manifest.model_validate_json(data)
    except (ValueError, ValidationError) as exc:
        raise BackupArchiveError(details={"reason": "The manifest is not valid."}) from exc


def _check_member(member: tarfile.TarInfo, seen: set[str]) -> None:
    """Reject a member that a Cerberus backup cannot hold.

    Functional: Only regular files with a known name pass, and each name passes one time.
    Technical: A blob name must follow the blob key rule, so it cannot leave its directory.
    Limits: MEMBER_COUNT_MAX members.
    Errors: BackupArchiveError.
    """
    name = member.name
    known = name in (DUMP_NAME, MANIFEST_NAME)
    if name.startswith(FILES_PREFIX):
        known = _is_blob_key(name.removeprefix(FILES_PREFIX))
    if not known or not member.isreg():
        raise BackupArchiveError(details={"reason": "A member is not safe."})
    if name in seen or len(seen) >= MEMBER_COUNT_MAX:
        raise BackupArchiveError(details={"reason": "A member is there two times."})
    seen.add(name)


def _read_members(stream: gzip.GzipFile, destination: Path | None) -> ArchiveContent:
    """Check each member of the tar stream, and extract it when there is a destination.

    Functional: The manifest must be the last member.
    Technical: Reads the tar as a stream, so the file is read one time.
    Errors: BackupArchiveError, BackupFormatError.
    """
    seen: set[str] = set()
    manifest: Manifest | None = None
    dump_sha256, dump_bytes, file_count, file_bytes = "", 0, 0, 0
    with tarfile.open(fileobj=stream, mode="r|") as archive:
        for member in archive:
            _check_member(member, seen)
            source = archive.extractfile(member)
            if manifest is not None or source is None:
                raise BackupArchiveError(details={"reason": "The manifest is not last."})
            if member.name == MANIFEST_NAME:
                if member.size > MANIFEST_BYTES_MAX:
                    raise BackupArchiveError(details={"reason": "The manifest is too large."})
                manifest = _parse_manifest(source.read())
                continue
            target = None if destination is None else destination / member.name
            digest = _copy_member(source, target)
            if member.name == DUMP_NAME:
                dump_sha256, dump_bytes = digest, member.size
            else:
                file_count += 1
                file_bytes += member.size
    if manifest is None or DUMP_NAME not in seen:
        raise BackupArchiveError(details={"reason": "The archive is not complete."})
    return ArchiveContent(
        manifest=manifest,
        file_count=file_count,
        file_bytes=file_bytes,
        dump_bytes=dump_bytes,
        dump_sha256=dump_sha256,
    )


# ==================== CORE ====================


# :::srv:::write:::
# manifest goes last
def write_archive(
    path: Path, dump: Path, data_dir: Path, manifest: Manifest
) -> tuple[Manifest, int]:
    """Write a new archive with the dump, the blob files, and the manifest.

    Functional: Returns the manifest with the true file totals, and the count of skipped files.
    Technical: A gzip tar, made with mode 0600. The dump goes first, then the files in key
        order, then the manifest.
    Errors: BackupFilesError; OSError goes to the caller.
    """
    keys, skipped = list_blobs(data_dir)
    count, size = 0, 0
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as file, tarfile.open(fileobj=file, mode="w:gz") as archive:
        _add_file(archive, DUMP_NAME, dump)
        for key in keys:
            added = _add_file(archive, FILES_PREFIX + key, data_dir / key)
            if added is not None:
                count, size = count + 1, size + added
        final = manifest.model_copy(update={"file_count": count, "file_bytes": size})
        data = final.model_dump_json().encode()
        info = tarfile.TarInfo(MANIFEST_NAME)
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
    return final, skipped


# :::srv:::read:::
def read_archive(path: Path, destination: Path | None = None) -> ArchiveContent:
    """Read a whole archive, check it, and extract it when there is a destination.

    Functional: A damaged, truncated, or unsafe archive fails. The totals and the dump hash
        must match the manifest.
    Technical: Reads the gzip stream to its end, which checks the gzip checksum.
    Errors: BackupArchiveError, BackupFormatError.
    """
    try:
        with gzip.open(path, "rb") as stream:
            content = _read_members(stream, destination)
            while stream.read(CHUNK_BYTES):
                pass
    except (OSError, EOFError, zlib.error, tarfile.TarError) as exc:
        raise BackupArchiveError(details={"reason": type(exc).__name__}) from exc
    manifest = content.manifest
    if content.dump_sha256 != manifest.dump_sha256:
        raise BackupArchiveError(details={"reason": "The dump checksum is wrong."})
    totals = (content.file_count, content.file_bytes)
    if totals != (manifest.file_count, manifest.file_bytes):
        raise BackupArchiveError(details={"reason": "The file totals are wrong."})
    return content
