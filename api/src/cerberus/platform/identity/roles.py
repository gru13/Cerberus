"""Intent: Define the roles of a member (decision 0001)."""

from enum import StrEnum


class Role(StrEnum):
    """What a member can do in an organization."""

    LEARNER = "learner"
    AUTHOR = "author"
    ADMIN = "admin"
