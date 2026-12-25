"""Intent: Define the columns that tables share (tenancy: decision 0001)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, MetaData, func
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

# Why: fixed names let migrations change or drop a constraint on every database.
NAMING_CONVENTION = {
    "pk": "pk_%(table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
}


class Base(DeclarativeBase):
    """Base of all Cerberus tables: a UUIDv7 id and two UTC timestamps.

    Functional: The database sets `created_at` and `updated_at`; an update renews `updated_at`.
    Technical: `uuid.uuid7` ids sort by creation time, which keeps the primary key index
        compact. The columns are `timestamptz`, which stores UTC.
    Limits: SQLAlchemy adds `updated_at = now()` to its own UPDATE statements. Plain SQL and
        `ON CONFLICT DO UPDATE` must set the column themselves.
    """

    metadata = MetaData(naming_convention=NAMING_CONVENTION)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    @declared_attr.directive
    def __mapper_args__(cls) -> dict[str, Any]:
        """Read database defaults back at once, because async code cannot load them later."""
        return {"eager_defaults": True}


class TenantMixin:
    """The owner of a row: one organization and one user.

    Functional: Every table uses this mixin, except `orgs` and `users`.
    Technical: Two required, indexed foreign keys. A delete of a referenced row fails.
    """

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
