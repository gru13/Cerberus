"""Intent: Define the errors of the backup module."""

from typing import ClassVar

from cerberus.errors import CerberusError


class BackupError(CerberusError):
    """A backup or a restore fails for a reason that no other class names."""

    code: ClassVar[str] = "backup.failed"
    message: ClassVar[str] = "The backup operation fails."


class BackupExistsError(BackupError):
    """The output file is already there."""

    code: ClassVar[str] = "backup.output.exists"
    message: ClassVar[str] = "The output file exists. The backup does not replace it."


class BackupFilesError(BackupError):
    """A file or a directory of the backup cannot be read or written."""

    code: ClassVar[str] = "backup.files.failed"
    message: ClassVar[str] = "A file operation of the backup fails."


class BackupNotMigratedError(BackupError):
    """The database has no revision, so it holds nothing that Cerberus made."""

    code: ClassVar[str] = "backup.database.not_migrated"
    message: ClassVar[str] = "The database has no schema. Run cerberus migrate first."


class BackupNotFoundError(BackupError):
    """The restore file is not there."""

    code: ClassVar[str] = "backup.file.not_found"
    message: ClassVar[str] = "The restore does not find the backup file."


class BackupArchiveError(BackupError):
    """The archive is damaged, incomplete, or holds a member that is not safe."""

    code: ClassVar[str] = "backup.archive.invalid"
    message: ClassVar[str] = "The backup file is not a valid Cerberus backup."


class BackupFormatError(BackupError):
    """The manifest names a format that this code does not know."""

    code: ClassVar[str] = "backup.archive.format"
    message: ClassVar[str] = "This version does not know the format of the backup."


class BackupNewerError(BackupError):
    """The backup holds a database revision that this code does not know."""

    code: ClassVar[str] = "backup.revision.newer"
    message: ClassVar[str] = "The backup is from a newer version of Cerberus."


class BackupSpaceError(BackupError):
    """The disk at the data directory cannot hold the files of the backup."""

    code: ClassVar[str] = "backup.disk.full"
    message: ClassVar[str] = "The disk does not have enough free space for the restore."


class BackupTargetNotEmptyError(BackupError):
    """The database or the data directory already holds data."""

    code: ClassVar[str] = "backup.target.not_empty"
    message: ClassVar[str] = "The target has data. Use --replace to overwrite it."


class BackupClientsError(BackupError):
    """A different client, such as the API, uses the database."""

    code: ClassVar[str] = "backup.target.in_use"
    message: ClassVar[str] = "Other clients use the database. Stop the API first."


class BackupInterruptedError(BackupError):
    """An earlier restore stopped half way and keeps the old files."""

    code: ClassVar[str] = "backup.restore.interrupted"
    message: ClassVar[str] = "An earlier restore did not finish. Read the backup notes first."


class BackupMigrateError(BackupError):
    """The restore succeeds, but the upgrade to the newest revision fails."""

    code: ClassVar[str] = "backup.restore.migrate"
    message: ClassVar[str] = "The restore succeeds, but the migration fails. Run cerberus migrate."


class BackupToolError(BackupError):
    """A Postgres tool ends with an error; the details give a fixed reason."""

    code: ClassVar[str] = "backup.tool.failed"
    message: ClassVar[str] = "A Postgres tool fails."


class BackupToolMissingError(BackupToolError):
    """A Postgres tool is not on PATH."""

    code: ClassVar[str] = "backup.tool.missing"
    message: ClassVar[str] = "A Postgres tool is missing. Install the Postgres 18 client."


class BackupToolTimeoutError(BackupToolError):
    """A Postgres tool runs longer than its limit."""

    code: ClassVar[str] = "backup.tool.timeout"
    message: ClassVar[str] = "A Postgres tool exceeds its time limit."
