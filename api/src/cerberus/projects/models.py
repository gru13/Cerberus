"""Intent: Define the tables of projects with their versions."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Double,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from cerberus.platform.db.base import Base, TenantMixin

# ==================== DATA ====================


# :::tbl:::
class Project(TenantMixin, Base):
    """One project of an organization. `removed` means that the repository lost it."""

    __tablename__ = "projects"
    __table_args__ = (UniqueConstraint("org_id", "name"),)

    name: Mapped[str] = mapped_column(String(50))
    removed: Mapped[bool] = mapped_column(server_default=false())


# :::tbl:::
# files at one commit
class ProjectVersion(TenantMixin, Base):
    """One project at one commit.

    Functional: `registered` has valid files and no finished build. `available` has an image
        whose tests pass. `broken` has a bad file, or a build or a test run that fails.
    Technical: The image and test columns have a value only for `available`.
    """

    __tablename__ = "project_versions"
    __table_args__ = (
        UniqueConstraint("project_id", "version_no"),
        UniqueConstraint("project_id", "commit_sha"),
        CheckConstraint("status IN ('registered', 'available', 'broken')", name="status_valid"),
        CheckConstraint(
            "status <> 'available' OR (image_id IS NOT NULL AND test_count IS NOT NULL"
            " AND test_runtime_s IS NOT NULL AND built_at IS NOT NULL)",
            name="image_present",
        ),
        CheckConstraint("(status = 'broken') = (failure IS NOT NULL)", name="failure_matches"),
        CheckConstraint(
            "status = 'broken' OR (config IS NOT NULL AND tasks IS NOT NULL)", name="files_present"
        ),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"))
    version_no: Mapped[int]
    repo_url: Mapped[str] = mapped_column(Text)
    repo_path: Mapped[str] = mapped_column(Text)
    commit_sha: Mapped[str] = mapped_column(String(40))
    # Why: a broken file has no valid content, so it is SQL NULL, not JSON `null`.
    config: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    tasks: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    # Why: Postgres rewrites an IN check on a varchar column when it restores a backup.
    status: Mapped[str] = mapped_column(Text)
    failure: Mapped[str | None] = mapped_column(Text)
    image_id: Mapped[str | None] = mapped_column(Text)
    test_count: Mapped[int | None]
    test_runtime_s: Mapped[float | None] = mapped_column(Double)
    built_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
