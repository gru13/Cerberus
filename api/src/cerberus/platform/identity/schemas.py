"""Intent: Define the data shapes of the identity service."""

import uuid

from pydantic import BaseModel, ConfigDict, Field

from cerberus.platform.identity.roles import Role


class IdentitySeed(BaseModel):
    """One organization with one member that must exist."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    org_slug: str = Field(min_length=1, max_length=63)
    org_name: str = Field(min_length=1, max_length=200)
    handle: str = Field(min_length=1, max_length=63)
    display_name: str = Field(min_length=1, max_length=200)
    roles: frozenset[Role] = Field(min_length=1)


class SeededIdentity(BaseModel):
    """The ids of a seeded identity."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    org_id: uuid.UUID
    user_id: uuid.UUID
    created: bool
