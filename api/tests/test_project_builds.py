"""Intent: Test the builds of the sync with a fake Docker on a real database."""

import asyncio
import json
import logging
from pathlib import Path

import pytest
from alembic import command
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from cerberus.cli import app as cli
from cerberus.config import load_settings
from cerberus.main import create_app
from cerberus.platform.docker.errors import DockerUnavailableError
from cerberus.platform.logging.events import EVENT_LOGGER_NAME
from cerberus.projects.schemas import SyncedProject
from cerberus.projects.sync import sync_content
from database import run_sql, schema
from docker_fakes import FakeDocker, install
from test_migration_chain import with_alembic
from test_projects import commit, git, write_project

COLUMNS = "status, image_id, test_count, test_runtime_s IS NOT NULL, built_at IS NOT NULL, failure"
ROWS = f"SELECT {COLUMNS} FROM project_versions ORDER BY repo_path"  # noqa: S608


# :::tst:::hlp:::
@pytest.fixture
def docker(monkeypatch: pytest.MonkeyPatch) -> FakeDocker:
    return install(monkeypatch)


@pytest.fixture
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "content-repository"
    git("init", "--quiet", "--initial-branch=main", str(path))
    write_project(path, "alpha", "alpha")
    write_project(path, "beta", "beta")
    commit(path, "first")
    monkeypatch.setenv("CERBERUS_CONTENT_URL", path.as_uri())
    return path


def sync() -> dict[str, SyncedProject]:
    result = asyncio.run(sync_content(load_settings()))
    return {project.name: project for project in result.projects}


def latest() -> dict[str, dict[str, object]]:
    with TestClient(create_app()) as client:
        items = client.get("/api/v1/projects").json()["items"]
    return {item["name"]: item["latest"] for item in items}


def states(url: str) -> list[object]:
    return [row[0] for row in run_sql(url, ROWS)]


# :::tst:::int:::
def test_a_passed_build_is_saved_one_time(
    migrated_database: str, repository: Path, docker: FakeDocker
) -> None:
    assert sync()["alpha"].test_count == 1
    assert run_sql(migrated_database, ROWS)[0] == ("available", "sha256:alpha", 1, True, True, None)
    version = latest()["alpha"]
    assert (version["status"], version["test_count"]) == ("available", 1)
    assert version["built_at"] is not None
    assert version["test_runtime_s"] is not None
    assert "image_id" not in version

    again = sync()["alpha"]

    assert (again.status, again.test_count) == ("unchanged", None)
    assert docker.builds == ["alpha", "beta"]


def test_a_missing_image_is_built_again(
    migrated_database: str, repository: Path, docker: FakeDocker
) -> None:
    sync()
    docker.images = {image for image in docker.images if "beta" in image}

    again = sync()

    assert (again["alpha"].status, again["alpha"].test_count) == ("unchanged", 1)
    assert docker.builds == ["alpha", "beta", "alpha"]


@pytest.mark.parametrize("problem", ["bad_builds", "failing_tests"])
def test_a_broken_project_is_tried_again(
    migrated_database: str, repository: Path, docker: FakeDocker, problem: str
) -> None:
    getattr(docker, problem).add("alpha")

    first = sync()

    assert (first["alpha"].status, first["beta"].status) == ("broken", "added")
    assert run_sql(migrated_database, ROWS)[0][:5] == ("broken", None, None, False, False)
    assert latest()["alpha"]["failure"] == first["alpha"].failure
    assert first["alpha"].failure

    getattr(docker, problem).clear()
    second = sync()["alpha"]

    assert (second.status, second.failure, second.test_count) == ("changed", None, 1)
    assert states(migrated_database) == ["available", "available"]


def test_a_docker_stop_keeps_the_finished_builds(
    migrated_database: str, repository: Path, docker: FakeDocker
) -> None:
    docker.down_for.add("beta")

    with pytest.raises(DockerUnavailableError):
        sync()

    assert states(migrated_database) == ["available", "registered"]
    docker.down_for.clear()
    assert sync()["beta"].test_count == 1
    assert states(migrated_database) == ["available", "available"]


def test_the_command_fails_without_docker(
    migrated_database: str, repository: Path, docker: FakeDocker
) -> None:
    docker.down = True

    result = CliRunner().invoke(cli, ["sync"])

    assert result.exit_code == 1
    assert "docker.unavailable" in result.output
    assert states(migrated_database) == ["registered", "registered"]


def test_bad_files_are_not_built(
    migrated_database: str, repository: Path, docker: FakeDocker
) -> None:
    (repository / "projects" / "alpha" / "project.yaml").write_text("{{ not yaml")
    commit(repository, "break")

    assert sync()["alpha"].status == "broken"
    assert docker.builds == ["beta"]


def test_the_log_has_each_step_without_build_output(
    migrated_database: str,
    repository: Path,
    docker: FakeDocker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    docker.bad_builds.add("beta")
    caplog.set_level(logging.INFO, logger=EVENT_LOGGER_NAME)

    sync()

    lines = [json.loads(r.getMessage()) for r in caplog.records if r.name == EVENT_LOGGER_NAME]
    events = [line["event"] for line in lines if line["event"].startswith("project.")]
    assert events == [
        "project.added",
        "project.added",
        "project.build",
        "project.available",
        "project.build",
        "project.broken",
        "project.sync",
    ]
    assert len({line["trace_id"] for line in lines if line["event"].startswith("project.")}) == 1
    assert "the-build-output" not in caplog.text


def test_downgrade_keeps_an_available_version(
    migrated_database: str, repository: Path, docker: FakeDocker
) -> None:
    sync()
    before = schema(migrated_database)

    with_alembic(lambda config: command.downgrade(config, "0002"))
    assert run_sql(migrated_database, "SELECT DISTINCT status FROM project_versions") == [
        ("registered",)
    ]
    with_alembic(lambda config: command.upgrade(config, "head"))

    assert schema(migrated_database) == before
