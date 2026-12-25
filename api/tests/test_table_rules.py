"""Intent: Test the rules that the core tables enforce."""

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from cerberus.platform.db import session_scope
from cerberus.platform.identity.models import Membership, UserSetting
from database import Factory, run_with_sessions


@pytest.mark.parametrize("roles", [[], ["owner"], ["admin", "admin"], [None], ["learner", None]])
def test_database_rejects_bad_roles(migrated_database: str, roles: list[str]) -> None:
    async def check(factory: Factory) -> None:
        with pytest.raises(IntegrityError, match="ck_memberships_roles_valid"):
            async with session_scope(factory) as session:
                member = (await session.scalars(select(Membership))).one()
                member.roles = roles

    run_with_sessions(check)


def test_setting_keys_are_unique_for_each_user(migrated_database: str) -> None:
    async def check(factory: Factory) -> None:
        async with session_scope(factory) as session:
            member = (await session.scalars(select(Membership))).one()
        ids = {"org_id": member.org_id, "user_id": member.user_id}
        async with session_scope(factory) as session:
            session.add(UserSetting(**ids, key="theme", value={"dark": True}))
        with pytest.raises(IntegrityError, match="uq_settings_org_id_user_id_key"):
            async with session_scope(factory) as session:
                session.add(UserSetting(**ids, key="theme", value=1))
        async with session_scope(factory) as session:
            assert (await session.scalars(select(UserSetting.value))).all() == [{"dark": True}]

    run_with_sessions(check)
