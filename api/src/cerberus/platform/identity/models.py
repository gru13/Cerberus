"""Intent: Define the tables of the tenant identity (with user settings).

Why: `orgs` and `users` do not use TenantMixin. They are the tenant identities that
`org_id` and `user_id` point to, so these columns would point to the row itself.
"""

from typing import Any

from sqlalchemy import CheckConstraint, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from cerberus.platform.db.base import Base, TenantMixin
from cerberus.platform.identity.roles import Role

# Why: each known role counts one time, so an unknown, double, or NULL item breaks the sum.
ROLES_CHECK = "cardinality(roles) > 0 AND cardinality(roles) = " + " + ".join(
    f"(array_position(roles, '{role.value}') IS NOT NULL)::int" for role in Role
)


class Org(Base):
    """An organization that owns data. Local mode has one."""

    __tablename__ = "orgs"

    slug: Mapped[str] = mapped_column(String(63), unique=True)
    name: Mapped[str] = mapped_column(String(200))


class User(Base):
    """A person with an account."""

    __tablename__ = "users"

    handle: Mapped[str] = mapped_column(String(63), unique=True)
    display_name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(320))


class Membership(TenantMixin, Base):
    """The roles of one user in one organization."""

    __tablename__ = "memberships"
    __table_args__ = (
        UniqueConstraint("org_id", "user_id"),
        CheckConstraint(ROLES_CHECK, name="roles_valid"),
    )

    roles: Mapped[list[str]] = mapped_column(ARRAY(Text))


class UserSetting(TenantMixin, Base):
    """One setting that a user chooses, as a key with a JSON value.

    Functional: Holds preferences only. Never put a secret here; story 8.7 stores secrets.
    Technical: One row for each organization, user, and key.
    """

    __tablename__ = "settings"
    __table_args__ = (UniqueConstraint("org_id", "user_id", "key"),)

    key: Mapped[str] = mapped_column(String(200))
    # Why: a setting is any JSON value; the module that owns the key validates it.
    value: Mapped[Any] = mapped_column(JSONB)
