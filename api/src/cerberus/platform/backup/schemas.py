"""Intent: Define the data of the backup module."""

from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

FORMAT_VERSION = 1


# :::sch:::
class Manifest(BaseModel):
    """The last member of an archive; its presence shows that the archive is complete."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    format: int
    created_at: datetime
    cerberus_version: str
    database_revision: str
    file_count: int = Field(ge=0)
    file_bytes: int = Field(ge=0)
    dump_sha256: str


# :::sch:::
class ArchiveContent(BaseModel):
    """What one full read of an archive finds."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    manifest: Manifest
    file_count: int
    file_bytes: int
    dump_bytes: int
    dump_sha256: str


# :::sch:::out:::
class BackupResult(BaseModel):
    """The result of one backup."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    path: Path
    manifest: Manifest
    files_skipped: int


# :::sch:::out:::
class RestoreResult(BaseModel):
    """The result of one restore."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    path: Path
    file_count: int
    revision_backup: str
    revision_after: str | None
