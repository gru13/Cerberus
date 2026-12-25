"""Intent: Test the identity seed of the first start."""

import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import select

from cerberus.config import load_settings
from cerberus.platform.bootstrap import migrate_database
from cerberus.platform.db import session_scope
from cerberus.platform.identity.models import Membership, Org, User
from cerberus.platform.identity.roles import Role
from database import Factory, run_with_sessions


def test_first_start_creates_the_local_identity(migrated_database: str) -> None:
    async def check(factory: Factory) -> None:
        async with session_scope(factory) as session:
            org = (await session.scalars(select(Org))).one()
            user = (await session.scalars(select(User))).one()
            member = (await session.scalars(select(Membership))).one()

        assert (org.slug, user.handle) == ("local", "local")
        assert (member.org_id, member.user_id) == (org.id, user.id)
        assert set(member.roles) == set(Role)
        assert org.id.version == 7
        assert org.created_at.utcoffset() == timedelta(0)

    run_with_sessions(check)


def test_second_seed_keeps_user_changes(migrated_database: str) -> None:
    async def rename(factory: Factory) -> None:
        async with session_scope(factory) as session:
            user = (await session.scalars(select(User))).one()
            before = user.updated_at
            user.display_name = "My name"
            await session.flush()
            assert user.updated_at > before

    async def check(factory: Factory) -> None:
        async with session_scope(factory) as session:
            user = (await session.scalars(select(User))).one()
            assert user.display_name == "My name"

    run_with_sessions(rename)
    asyncio.run(migrate_database(load_settings()))
    run_with_sessions(check)


def test_hosted_mode_seeds_nothing(empty_database: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CERBERUS_MODE", "hosted")
    asyncio.run(migrate_database(load_settings()))

    async def check(factory: Factory) -> None:
        async with session_scope(factory) as session:
            assert (await session.scalars(select(Org))).all() == []
            assert (await session.scalars(select(User))).all() == []

    run_with_sessions(check)
