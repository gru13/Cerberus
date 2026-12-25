"""Intent: Test the role check of an endpoint with local auth."""

import json
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from cerberus.main import create_app
from cerberus.platform.identity.access import PrincipalDep, require_role
from cerberus.platform.identity.auth import Principal
from cerberus.platform.identity.roles import Role
from cerberus.platform.logging import EntityRef, log_event
from database import run_sql

# :::hlp:::
type Author = Annotated[Principal, Depends(require_role(Role.AUTHOR))]
type AuthorOrAdmin = Annotated[Principal, Depends(require_role(Role.AUTHOR, Role.ADMIN))]


def write_line(event: str) -> None:
    service = EntityRef(type="Service", id="api")
    log_event(
        level="info",
        event=event,
        msg="The test endpoint runs.",
        subject=service,
        predicate="runs",
        object_=service,
    )


def make_app() -> FastAPI:
    app = create_app()

    @app.get("/author")
    async def author(principal: Author) -> list[str]:
        return sorted(principal.roles)

    @app.get("/either")
    async def either(principal: AuthorOrAdmin) -> str:
        return str(principal.user_id)

    @app.get("/signed")
    async def signed(principal: PrincipalDep) -> list[str]:
        write_line("test.signed")
        return [str(principal.org_id), str(principal.user_id)]

    @app.get("/open")
    async def open_route() -> None:
        write_line("test.open")

    return app


def set_roles(url: str, *roles: str) -> None:
    names = ", ".join(f"'{role}'" for role in roles)
    run_sql(url, f"UPDATE memberships SET roles = ARRAY[{names}]")  # noqa: S608 (fixed role names)


# :::tst:::int:::
def test_local_user_reaches_a_role_endpoint(migrated_database: str) -> None:
    with TestClient(make_app()) as client:
        response = client.get("/author")

    assert response.status_code == 200
    assert response.json() == ["admin", "author", "learner"]


def test_removed_role_gives_403_at_once(migrated_database: str) -> None:
    with TestClient(make_app()) as client:
        assert client.get("/either").status_code == 200
        set_roles(migrated_database, "learner")
        response = client.get("/either")

    assert response.status_code == 403
    assert response.json()["code"] == "auth.role_missing"
    assert response.json()["details"] == {"roles": "admin, author"}


@pytest.mark.parametrize("role", ["author", "admin"])
def test_one_of_the_roles_is_enough(migrated_database: str, role: str) -> None:
    set_roles(migrated_database, role)

    with TestClient(make_app()) as client:
        assert client.get("/either").status_code == 200


def test_admin_does_not_imply_author(migrated_database: str) -> None:
    set_roles(migrated_database, "admin")

    with TestClient(make_app()) as client:
        response = client.get("/author")

    assert response.status_code == 403
    assert response.json()["details"] == {"roles": "author"}


def test_database_without_tables_gives_identity_missing(empty_database: str) -> None:
    with TestClient(make_app()) as client:
        response = client.get("/author")

    assert response.status_code == 503
    assert response.json()["code"] == "identity.missing"


def test_database_without_the_user_gives_identity_missing(migrated_database: str) -> None:
    run_sql(migrated_database, "DELETE FROM memberships")

    with TestClient(make_app()) as client:
        response = client.get("/author")

    assert response.status_code == 503
    assert response.json()["code"] == "identity.missing"


def test_database_down_gives_database_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CERBERUS_DATABASE_URL", "postgresql://cerberus@127.0.0.1:1/cerberus")

    with TestClient(make_app()) as client:
        response = client.get("/author")

    assert response.status_code == 503
    assert response.json()["code"] == "database.unavailable"


def test_log_lines_carry_the_ids_only_during_the_request(
    migrated_database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with TestClient(make_app()) as client:
        org_id, user_id = client.get("/signed").json()
        assert client.get("/open").status_code == 200

    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    by_event = {line["event"]: line for line in lines}
    assert (by_event["test.signed"]["org_id"], by_event["test.signed"]["user_id"]) == (
        org_id,
        user_id,
    )
    assert "org_id" not in by_event["test.open"]
    assert "user_id" not in by_event["test.open"]
