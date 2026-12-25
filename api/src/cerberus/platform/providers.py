"""Intent: Choose what each deployment mode provides (decision 0001).

Why: This is the only module that reads `settings.mode`. Story 8.3.1 adds the providers.
"""

from cerberus.config import Settings
from cerberus.platform.identity.roles import Role
from cerberus.platform.identity.schemas import IdentitySeed

LOCAL_NAME = "local"


def identity_seed(settings: Settings) -> IdentitySeed | None:
    """Return the identity that the database must hold from the first start.

    Functional: Local mode gives the local user with all roles. Hosted mode gives nothing.
    Technical: A fixed value; no I/O.
    """
    if settings.mode != "local":
        return None
    return IdentitySeed(
        org_slug=LOCAL_NAME,
        org_name="Local",
        handle=LOCAL_NAME,
        display_name="Local user",
        roles=frozenset(Role),
    )
