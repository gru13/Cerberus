"""Intent: Run the steps of the backup operations."""

import asyncio
import os
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from alembic.script import ScriptDirectory
from sqlalchemy.exc import SQLAlchemyError

from cerberus import __version__
from cerberus.config import Settings
from cerberus.errors import CerberusError
from cerberus.platform.backup.archive import DUMP_NAME, read_archive, sha256_of, write_archive
from cerberus.platform.backup.database_checks import (
    database_clients,
    database_has_data,
    database_revision,
)
from cerberus.platform.backup.errors import (
    BackupClientsError,
    BackupError,
    BackupExistsError,
    BackupFilesError,
    BackupMigrateError,
    BackupNewerError,
    BackupNotFoundError,
    BackupNotMigratedError,
    BackupSpaceError,
    BackupTargetNotEmptyError,
)
from cerberus.platform.backup.postgres_tools import (
    dump_database,
    pg_target,
    run_restore_script,
    without_pg_environment,
    write_restore_script,
)
from cerberus.platform.backup.schemas import (
    FORMAT_VERSION,
    ArchiveContent,
    BackupResult,
    Manifest,
    RestoreResult,
)
from cerberus.platform.backup.staging import (
    NEW_NAME,
    check_no_interrupted_restore,
    has_files,
    swapped_files,
    work_directory,
)
from cerberus.platform.bootstrap import migrate_database
from cerberus.platform.constants import MB
from cerberus.platform.db.migrate import alembic_config
from cerberus.platform.logging import EntityRef, log_event

BACKUP_DIR_NAME = "backups"
BACKUP_DIR_MODE = 0o700
FREE_BYTES_MARGIN = 64 * MB


# ==================== HELPERS ====================


def _log(
    event: str,
    service: str,
    predicate: str,
    msg: str,
    path: Path,
    detail: str,
    level: Literal["info", "error"] = "info",
) -> None:
    """Log the end of one backup or restore.

    Functional: The line names the file, not its directory.
    Technical: One event with its triple.
    """
    log_event(
        level=level,
        event=event,
        msg=msg,
        subject=EntityRef(type="Service", id=service),
        predicate=predicate,
        object_=EntityRef(type="Backup", id=path.name),
        detail=detail,
    )


def _log_fail(event: str, service: str, msg: str, path: Path, error: CerberusError) -> None:
    """Log a failed backup or restore with the code and the fixed reason.

    Functional: The line holds no tool output and no connection value.
    Technical: Takes only `code` and the `reason` detail of the error.
    """
    detail = f"code={error.code} reason={error.details.get('reason')}"
    _log(event, service, "fails", msg, path, detail, level="error")


def _default_output(data_dir: Path) -> Path:
    """Make the private backup directory and return the default file path.

    Functional: The name holds the UTC time to the second.
    Technical: mkdir plus chmod, because the umask can change the mkdir mode.
    """
    directory = data_dir / BACKUP_DIR_NAME
    data_dir.mkdir(mode=BACKUP_DIR_MODE, parents=True, exist_ok=True)
    directory.mkdir(mode=BACKUP_DIR_MODE, exist_ok=True)
    directory.chmod(BACKUP_DIR_MODE)
    return directory / f"cerberus-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.tar.gz"


# never replaces
def _publish(temporary: Path, output: Path) -> None:
    """Give the finished archive its name.

    Functional: An existing file stays as it is.
    Technical: A hard link fails when the name exists. A file system without hard links gets
        a check, then a rename.
    Errors: BackupExistsError.
    """
    try:
        os.link(temporary, output)
    except FileExistsError as exc:
        raise BackupExistsError(details={"path": str(output)}) from exc
    except OSError:
        if output.exists():
            raise BackupExistsError(details={"path": str(output)}) from None
        os.rename(temporary, output)


def _write_backup(settings: Settings, output: Path) -> BackupResult:
    """Dump the database, then pack the files, into a new file.

    Functional: A failure leaves no file.
    Technical: Works in a temporary directory beside the output, then gives the name.
    Errors: BackupExistsError, BackupNotMigratedError, BackupToolError, BackupFilesError,
        DatabaseUnavailableError.
    Why: The database is first. A blob is written before the row that names it, so the files
        that are copied later are a superset of the files that the dump names.
    Limits: A blob that is deleted while the API runs can be absent from the files.
    """
    if output.exists(follow_symlinks=False):
        raise BackupExistsError(details={"path": str(output)})
    check_no_interrupted_restore(settings.data_dir)
    revision = database_revision(settings)
    if revision is None:
        raise BackupNotMigratedError
    output.parent.mkdir(mode=BACKUP_DIR_MODE, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".backup-") as scratch:
        dump = Path(scratch) / DUMP_NAME
        dump_database(pg_target(settings), dump)
        draft = Manifest(
            format=FORMAT_VERSION,
            created_at=datetime.now(UTC),
            cerberus_version=__version__,
            database_revision=revision,
            file_count=0,
            file_bytes=0,
            dump_sha256=sha256_of(dump),
        )
        temporary = Path(scratch) / "archive"
        manifest, skipped = write_archive(temporary, dump, settings.data_dir, draft)
        _publish(temporary, output)
    return BackupResult(path=output, manifest=manifest, files_skipped=skipped)


def _find_backup(data_dir: Path, file: Path) -> Path:
    """Return the path of the backup file that the user names.

    Functional: A bare name that is not here is looked for in the backup directory.
    Technical: Path checks only.
    Errors: BackupNotFoundError.
    """
    if file.is_file():
        return file
    if len(file.parts) == 1 and (data_dir / BACKUP_DIR_NAME / file).is_file():
        return data_dir / BACKUP_DIR_NAME / file
    raise BackupNotFoundError(details={"path": str(file)})


def _check_target(settings: Settings, content: ArchiveContent, replace: bool) -> None:
    """Check everything about the target before a restore changes it.

    Functional: Stops for a newer backup, a connected client, data, or a full disk.
    Technical: Reads the Alembic scripts, the database, and the free space.
    Errors: BackupNewerError, BackupClientsError, BackupTargetNotEmptyError, BackupSpaceError.
    """
    revision = content.manifest.database_revision
    known = {s.revision for s in ScriptDirectory.from_config(alembic_config()).walk_revisions()}
    if revision not in known:
        raise BackupNewerError(details={"revision": revision[:40]})
    clients = database_clients(settings)
    if clients:
        raise BackupClientsError(details={"clients": clients})
    if not replace and (has_files(settings.data_dir) or database_has_data(settings)):
        raise BackupTargetNotEmptyError
    needed = content.file_bytes + 2 * content.dump_bytes + FREE_BYTES_MARGIN
    free = shutil.disk_usage(settings.data_dir).free
    if free < needed:
        raise BackupSpaceError(details={"needed_bytes": needed, "free_bytes": free})


def _apply(settings: Settings, path: Path, replace: bool) -> RestoreResult:
    """Restore one backup over the database and the blob directories.

    Functional: A failure before the end of the database step leaves the old state whole.
    Technical: Reads the archive two times: one check, then one extract. Makes the whole SQL
        script, swaps the directories, runs the script, then migrates.
    Errors: every BackupError subclass, DatabaseUnavailableError.
    """
    data_dir = settings.data_dir
    check_no_interrupted_restore(data_dir)
    data_dir.mkdir(mode=BACKUP_DIR_MODE, parents=True, exist_ok=True)
    content = read_archive(path)
    _check_target(settings, content, replace)
    target = pg_target(settings)
    with work_directory(data_dir) as work:
        staged = work / NEW_NAME
        read_archive(path, staged)
        script = work / "restore.sql"
        write_restore_script(target, staged / DUMP_NAME, script)
        with swapped_files(data_dir, work):
            run_restore_script(target, script)
    try:
        upgrade = asyncio.run(migrate_database(settings))
    except CerberusError as error:
        raise BackupMigrateError(details={"reason": error.code}) from error
    return RestoreResult(
        path=path,
        file_count=content.file_count,
        revision_backup=content.manifest.database_revision,
        revision_after=upgrade.revision_after,
    )


# ==================== CORE ====================


# :::srv:::flow:::
def create_backup(settings: Settings, output: Path | None = None) -> BackupResult:
    """Back up the database and the blob files into one new archive.

    Functional: Without `output`, the file goes to `<data_dir>/backups`. The API can run.
    Technical: See `_write_backup`; this adds the logs and the error classes.
    Errors: BackupError subclasses, DatabaseUnavailableError.
    """
    path = output or Path(BACKUP_DIR_NAME)
    try:
        path = output or _default_output(settings.data_dir)
        with without_pg_environment():
            result = _write_backup(settings, path)
    except CerberusError as error:
        _log_fail("backup.create.fail", "backup", "The backup fails.", path, error)
        raise
    except OSError as exc:
        error = BackupFilesError(details={"reason": type(exc).__name__})
        _log_fail("backup.create.fail", "backup", "The backup fails.", path, error)
        raise error from exc
    manifest = result.manifest
    detail = f"files={manifest.file_count} skipped={result.files_skipped}"
    msg = "The service creates the backup."
    _log("backup.create", "backup", "creates", msg, path, detail)
    return result


# :::srv:::flow:::
def restore_backup(settings: Settings, file: Path, *, replace: bool = False) -> RestoreResult:
    """Restore a backup, then upgrade the database to the newest revision.

    Functional: Refuses a target with data unless `replace` is set. The API must be stopped.
    Technical: See `_apply`; this adds the logs and the error classes.
    Errors: BackupError subclasses, DatabaseUnavailableError.
    """
    path = file
    try:
        path = _find_backup(settings.data_dir, file)
        with without_pg_environment():
            result = _apply(settings, path, replace)
    except CerberusError as error:
        _log_fail("backup.restore.fail", "restore", "The restore fails.", path, error)
        raise
    except (OSError, SQLAlchemyError) as exc:
        error = BackupError(details={"reason": type(exc).__name__})
        _log_fail("backup.restore.fail", "restore", "The restore fails.", path, error)
        raise error from exc
    detail = f"files={result.file_count} revision={result.revision_after}"
    msg = "The service restores the backup."
    _log("backup.restore", "restore", "restores", msg, path, detail)
    return result
