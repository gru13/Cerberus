"""Intent: Test the sync of the content repository with real git on a real database."""

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from cerberus.cli import app as cli
from cerberus.config import load_settings
from cerberus.errors import ConfigInvalidError
from cerberus.main import create_app
from cerberus.projects.errors import ContentUnavailableError, SyncBusyError
from cerberus.projects.sync import _sync_lock, sync_content
from database import run_sql
from docker_fakes import install

CONFIG = """name: {name}
title: Title of {name}
description: A small project.
languages: [python]
difficulty: 2
editable: [src/]
workdir: /workspace
test_report: reports/*.xml
"""
TASKS = {
    "version": "2.0.0",
    "tasks": [
        {"label": "run-project", "command": "true"},
        {"label": "run-tests", "command": "true"},
    ],
}


# :::tst:::hlp:::
def git(*args: str) -> None:
    subprocess.run(["git", *args], check=True)  # noqa: S603, S607


def commit(repository: Path, message: str) -> None:
    who = ["-C", str(repository), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    git(*who, "add", "--all")
    git(*who, "commit", "--quiet", "--allow-empty", "-m", message)


def write_project(repository: Path, folder: str, name: str, config: str = CONFIG) -> Path:
    project = repository / "projects" / folder
    (project / ".vscode").mkdir(parents=True, exist_ok=True)
    (project / "project.yaml").write_text(config.format(name=name))
    (project / ".vscode" / "tasks.json").write_text(json.dumps(TASKS))
    return project


@pytest.fixture
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "content-repository"
    git("init", "--quiet", "--initial-branch=main", str(path))
    write_project(path, "_template", "template")
    write_project(path, "minidb", "minidb")
    commit(path, "first")
    install(monkeypatch)
    monkeypatch.setenv("CERBERUS_CONTENT_URL", path.as_uri())
    return path


def statuses() -> dict[str, str]:
    result = asyncio.run(sync_content(load_settings()))
    return {project.name: project.status for project in result.projects}


def versions(url: str) -> int:
    return run_sql(url, "SELECT count(*) FROM project_versions")[0][0]  # ty: ignore[invalid-explicit-return]


# :::tst:::int:::
def test_sync_follows_the_repository(migrated_database: str, repository: Path) -> None:
    assert statuses() == {"minidb": "added", "template": "added"}
    assert statuses() == {"minidb": "unchanged", "template": "unchanged"}
    assert versions(migrated_database) == 2

    (repository / "projects" / "minidb" / "new.txt").write_text("x")
    commit(repository, "change")
    assert statuses() == {"minidb": "changed", "template": "unchanged"}

    shutil.rmtree(repository / "projects" / "_template")
    commit(repository, "remove")
    assert statuses() == {"minidb": "unchanged", "template": "removed"}
    assert statuses() == {"minidb": "unchanged"}

    write_project(repository, "_template", "template")
    commit(repository, "back")
    assert statuses() == {"minidb": "unchanged", "template": "added"}


def test_broken_files_give_broken_versions_once(migrated_database: str, repository: Path) -> None:
    write_project(repository, "minidb", "minidb", CONFIG + "surprise: 1\n")
    write_project(repository, "_bad", "bad", "{{ not yaml")
    commit(repository, "break")

    assert statuses() == {"bad": "broken", "minidb": "broken", "template": "added"}
    count = versions(migrated_database)
    assert statuses() == {"bad": "broken", "minidb": "broken", "template": "unchanged"}
    assert versions(migrated_database) == count

    with TestClient(create_app()) as client:
        items = {item["name"]: item for item in client.get("/api/v1/projects").json()["items"]}

    assert list(items) == ["bad", "minidb", "template"]
    assert items["bad"]["title"] == "bad"
    assert items["bad"]["difficulty"] is None
    assert items["minidb"]["latest"]["status"] == "broken"
    assert "surprise" in items["minidb"]["latest"]["failure"]
    assert items["template"]["title"] == "Title of template"
    assert items["template"]["latest"]["status"] == "available"
    assert items["template"]["latest"]["repo_path"] == "projects/_template"


def test_main_can_go_back_to_an_old_commit(migrated_database: str, repository: Path) -> None:
    statuses()
    (repository / "projects" / "minidb" / "new.txt").write_text("x")
    commit(repository, "change")
    statuses()
    git("-C", str(repository), "reset", "--quiet", "--hard", "HEAD~1")

    assert statuses() == {"minidb": "changed", "template": "unchanged"}
    assert versions(migrated_database) == 3


def test_a_failed_sync_changes_nothing(
    migrated_database: str, repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_project(repository, "copy", "minidb")
    commit(repository, "two folders, one name")
    result = CliRunner().invoke(cli, ["sync"])
    assert result.exit_code == 1
    assert "content.invalid" in result.output
    assert versions(migrated_database) == 0

    monkeypatch.setenv("CERBERUS_CONTENT_URL", str(repository / "missing"))
    with pytest.raises(ContentUnavailableError):
        asyncio.run(sync_content(load_settings()))


def test_command_prints_each_project(migrated_database: str, repository: Path) -> None:
    result = CliRunner().invoke(cli, ["sync"])

    assert result.exit_code == 0, result.output
    assert "can take some minutes" in result.output
    assert "minidb: added.\n  The image is ready. Tests that pass: 1." in result.output
    assert "2 added, 0 changed, 0 removed, 0 broken, 0 unchanged." in result.output


# :::tst:::unit:::
def test_second_sync_is_refused(tmp_path: Path) -> None:
    with _sync_lock(tmp_path), pytest.raises(SyncBusyError), _sync_lock(tmp_path):
        pass


@pytest.mark.parametrize(
    "url",
    ["-upload-pack=x", "http://host/r.git", "https://user:pw@host/r.git", "git@host:r", "relative"],
)
def test_bad_content_url_is_refused(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CERBERUS_CONTENT_URL", url)
    with pytest.raises(ConfigInvalidError) as caught:
        load_settings()
    assert "pw" not in str(caught.value.details)


def test_token_needs_https(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CERBERUS_CONTENT_TOKEN", "t")
    assert load_settings().content_token is not None

    monkeypatch.setenv("CERBERUS_CONTENT_URL", "file:///repository")
    with pytest.raises(ConfigInvalidError) as caught:
        load_settings()
    assert list(caught.value.details) == ["CERBERUS_CONTENT_TOKEN"]
