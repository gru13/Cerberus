"""Intent: Create identity rows that do not exist yet."""

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from cerberus.platform.identity.models import Membership, Org, User
from cerberus.platform.identity.schemas import IdentitySeed, SeededIdentity


async def seed_identity(session: AsyncSession, seed: IdentitySeed) -> SeededIdentity:
    """Create the organization, the user, and the membership of a seed.

    Functional: Keeps each row that exists, with the changes that a user made to it.
        `created` is true when this call adds at least one row.
    Technical: `INSERT ... ON CONFLICT DO NOTHING` on the unique keys, so two processes
        cannot make two rows. The caller owns the transaction.
    """
    new_org = await session.scalar(
        insert(Org)
        .values(slug=seed.org_slug, name=seed.org_name)
        .on_conflict_do_nothing(index_elements=[Org.slug])
        .returning(Org.id)
    )
    org_id = (
        new_org or (await session.scalars(select(Org.id).where(Org.slug == seed.org_slug))).one()
    )
    new_user = await session.scalar(
        insert(User)
        .values(handle=seed.handle, display_name=seed.display_name)
        .on_conflict_do_nothing(index_elements=[User.handle])
        .returning(User.id)
    )
    user_id = (
        new_user or (await session.scalars(select(User.id).where(User.handle == seed.handle))).one()
    )
    new_membership = await session.scalar(
        insert(Membership)
        .values(org_id=org_id, user_id=user_id, roles=sorted(seed.roles))
        .on_conflict_do_nothing(index_elements=[Membership.org_id, Membership.user_id])
        .returning(Membership.id)
    )
    created = any(row is not None for row in (new_org, new_user, new_membership))
    return SeededIdentity(org_id=org_id, user_id=user_id, created=created)
