"""Intent: Test the image code of a project with real Docker."""

import asyncio
import os
import pwd
import shutil
import subprocess
from pathlib import Path
from secrets import token_hex

import pytest

from cerberus.config import load_settings
from cerberus.platform.docker import docker_client
from cerberus.platform.interfaces import ProjectSource
from cerberus.projects.content import GitContent
from cerberus.projects.image_tests import run_image_tests
from cerberus.projects.images import LocalBuild
from cerberus.projects.schemas import ProjectConfig
from cerberus.projects.tasks import TaskFile

BASE = "busybox@sha256:5b0da975d434fb4475a57a353c505122dffbe8b066b7414a3a4391e20bc41028"
# The report exists only when the loopback interface is the one network interface.
RUN_TESTS = (
    '[ "$(ls /sys/class/net)" = lo ] && mkdir reports && '
    "echo '<testsuite><testcase name=\"offline\"/></testsuite>' > reports/r.xml"
)
TASKS = {
    "version": "2.0.0",
    "tasks": [
        {"label": "run-project", "command": "true"},
        {"label": "run-tests", "command": RUN_TESTS},
    ],
}


# :::tst:::hlp:::
def command(*args: str) -> None:
    subprocess.run(args, check=True, capture_output=True, timeout=60)  # noqa: S603


@pytest.fixture
def docker_present(monkeypatch: pytest.MonkeyPatch) -> None:
    # Why: the Docker snap can refuse the temporary HOME that conftest.py sets.
    monkeypatch.setenv("HOME", pwd.getpwuid(os.getuid()).pw_dir)
    program = shutil.which("docker")
    if program:
        args = [program, "version"]
        if subprocess.run(args, capture_output=True, timeout=60).returncode == 0:  # noqa: S603
            return
    if "CI" in os.environ:
        pytest.fail("Docker does not answer.")
    pytest.skip("Docker does not answer.")


async def check_build(name: str, repository: Path) -> None:
    settings = load_settings()
    content = GitContent(settings)
    docker = docker_client(settings)
    images = LocalBuild(docker, content)
    source: ProjectSource = (await content.projects())[0]
    assert await images.find(name, source) is None

    image = await images.prepare(name, source)
    config = ProjectConfig(
        name=name,
        title="t",
        description="d",
        languages=["sh"],
        editable=["src/"],
        test_report="reports/*.xml",
        workdir="/workspace",
        difficulty=1,
    )
    tasks = TaskFile.model_validate(TASKS)
    result = await run_image_tests(docker, image.image_id, config, tasks)
    assert (result.failure, result.test_count) == (None, 1)

    (repository / "projects" / "demo" / "new.txt").write_text("x")
    command("git", "-C", str(repository), "add", "--all")
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    command("git", "-C", str(repository), *who, "commit", "--quiet", "-m", "second")
    await content.fetch()
    command("docker", "rmi", "--force", image.reference)
    assert await images.find(name, source) is None
    assert (await images.prepare(name, source)).reference == image.reference


# :::tst:::int:::
def test_build_test_and_build_again(
    docker_present: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = f"cerberus-test-{token_hex(4)}"
    repository = tmp_path / "repository"
    project = repository / "projects" / "demo"
    project.mkdir(parents=True)
    (project / "Dockerfile").write_text(f"FROM {BASE}\nWORKDIR /workspace\nCOPY . .\n")
    command("git", "init", "--quiet", "--initial-branch=main", str(repository))
    command("git", "-C", str(repository), "add", "--all")
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    command("git", "-C", str(repository), *who, "commit", "--quiet", "-m", "first")
    monkeypatch.setenv("CERBERUS_CONTENT_URL", repository.as_uri())

    try:
        asyncio.run(check_build(name, repository))
    finally:
        listed = subprocess.run(  # noqa: S603
            ["docker", "image", "ls", "--quiet", f"cerberus-proj-{name}"],  # noqa: S607
            check=True,
            capture_output=True,
            text=True,
        )
        for image_id in set(listed.stdout.split()):
            command("docker", "rmi", "--force", image_id)
