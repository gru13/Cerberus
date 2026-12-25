"""Intent: Test what the core tables accept."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from cerberus.platform.db import Base, session_scope
from cerberus.platform.identity.models import Membership, Org, User, UserSetting
from database import Factory, run_with_sessions


async def expect_rejected(factory: Factory, row: Base, constraint: str) -> None:
    with pytest.raises(IntegrityError, match=constraint):
        async with session_scope(factory) as session:
            session.add(row)


async def seeded_ids(factory: Factory) -> dict[str, uuid.UUID]:
    async with session_scope(factory) as session:
        member = (await session.scalars(select(Membership))).one()
    return {"org_id": member.org_id, "user_id": member.user_id}


def test_duplicate_org_slug_is_rejected(migrated_database: str) -> None:
    async def check(factory: Factory) -> None:
        await expect_rejected(factory, Org(slug="local", name="Two"), "uq_orgs_slug")

    run_with_sessions(check)


def test_duplicate_user_handle_is_rejected(migrated_database: str) -> None:
    async def check(factory: Factory) -> None:
        row = User(handle="local", display_name="Two")
        await expect_rejected(factory, row, "uq_users_handle")

    run_with_sessions(check)


def test_duplicate_membership_is_rejected(migrated_database: str) -> None:
    async def check(factory: Factory) -> None:
        row = Membership(**await seeded_ids(factory), roles=["learner"])
        await expect_rejected(factory, row, "uq_memberships_org_id_user_id")

    run_with_sessions(check)


def test_setting_of_an_unknown_org_is_rejected(migrated_database: str) -> None:
    async def check(factory: Factory) -> None:
        ids = await seeded_ids(factory) | {"org_id": uuid.uuid7()}
        row = UserSetting(**ids, key="theme", value=1)
        await expect_rejected(factory, row, "fk_settings_org_id_orgs")

    run_with_sessions(check)


def test_json_value_round_trips(migrated_database: str) -> None:
    value = {"panes": [{"name": "editor", "size": 0.5}, []], "font": {"size": 14, "mono": None}}

    async def check(factory: Factory) -> None:
        ids = await seeded_ids(factory)
        async with session_scope(factory) as session:
            session.add(UserSetting(**ids, key="layout", value=value))
        async with session_scope(factory) as session:
            assert (await session.scalars(select(UserSetting.value))).one() == value

    run_with_sessions(check)


def test_update_renews_updated_at_only(migrated_database: str) -> None:
    async def check(factory: Factory) -> None:
        async with session_scope(factory) as session:
            org = (await session.scalars(select(Org))).one()
        created_at, updated_at = org.created_at, org.updated_at
        async with session_scope(factory) as session:
            (await session.scalars(select(Org))).one().name = "Renamed"
        async with session_scope(factory) as session:
            org = (await session.scalars(select(Org))).one()

        assert org.created_at == created_at
        assert org.updated_at > updated_at

    run_with_sessions(check)
