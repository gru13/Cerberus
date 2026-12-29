"""Intent: Test the image code of a project with a fake Docker.

Why: One file holds the fakes and the tests of one feature, so the fakes are not copied.
"""

import asyncio
import io
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

from cerberus.config import load_settings
from cerberus.platform.commands import CommandResult
from cerberus.platform.docker.errors import DockerFailedError, DockerUnavailableError
from cerberus.platform.interfaces import ProjectSource, RepositoryCommit
from cerberus.projects import content as content_module
from cerberus.projects.content import GitContent
from cerberus.projects.errors import ProjectBuildError
from cerberus.projects.image_tests import TestRun, run_image_tests
from cerberus.projects.images import LocalBuild
from cerberus.projects.reports import failure_text
from cerberus.projects.schemas import ProjectConfig
from cerberus.projects.scripts import script_for
from cerberus.projects.tasks import TaskFile

SHA = "a" * 40
SOURCE = ProjectSource(
    commit=RepositoryCommit(repository="r", commit_sha=SHA), repo_path="projects/minidb"
)
REFERENCE = f"cerberus-proj-minidb:{SHA[:12]}"
CONFIG = ProjectConfig(
    name="minidb",
    title="t",
    description="d",
    languages=["python"],
    editable=["src/"],
    test_report="reports/*.xml",
    workdir="/workspace",
    difficulty=1,
)
PASSED = b'<testsuite><testcase classname="a" name="b"/></testsuite>'
OK = CommandResult(code=0)


# :::tst:::hlp:::
def task_file(*tasks: dict[str, object]) -> TaskFile:
    labels = {task["label"] for task in tasks}
    required = [
        {"label": label, "command": "true"}
        for label in ("run-project", "run-tests")
        if label not in labels
    ]
    return TaskFile.model_validate({"version": "2.0.0", "tasks": [*tasks, *required]})


class FakeContent(GitContent):
    def __init__(self) -> None:
        pass

    async def archive(self, source: ProjectSource) -> bytes:
        return b"the archive"


class BuildDocker:
    def __init__(self, present: bool = False, build: CommandResult = OK) -> None:
        self.present = present
        self.build = build
        self.calls: list[tuple[list[str], bytes]] = []

    async def __call__(
        self,
        args: list[str],
        limit_s: float = 60,
        *,
        stdin: bytes = b"",
        output_bytes_max: int = 0,
    ) -> CommandResult:
        self.calls.append((args, stdin))
        if args[0] == "build":
            self.present = self.build.code == 0 and not self.build.timed_out
            return self.build
        if self.present:
            return CommandResult(code=0, stdout=b"sha256:1\n")
        return CommandResult(code=1, stderr=b"Error response from daemon: No such image: x")


class RunDocker:
    def __init__(
        self,
        report: bytes | None = PASSED,
        test: CommandResult = OK,
        *,
        early_report: bool = False,
        start: CommandResult = OK,
        raises: bool = False,
    ) -> None:
        self.report = report
        self.test = test
        self.ran = early_report
        self.start = start
        self.raises = raises
        self.calls: list[list[str]] = []

    async def __call__(
        self,
        args: list[str],
        limit_s: float = 60,
        *,
        stdin: bytes = b"",
        output_bytes_max: int = 0,
    ) -> CommandResult:
        self.calls.append(args)
        if args[0] == "run":
            return self.start
        if "find" in args:
            found = b"./reports/r.xml\0./other.xml\0" if self.ran and self.report else b""
            return CommandResult(code=0, stdout=found)
        if "cat" in args:
            return CommandResult(code=0, stdout=self.report or b"")
        if "timeout" in args:
            if self.raises:
                raise DockerUnavailableError
            self.ran = True
            return self.test
        return OK


def run(docker: RunDocker) -> TestRun:
    return asyncio.run(run_image_tests(docker, "sha256:1", CONFIG, task_file()))


def assert_removed(docker: RunDocker) -> None:
    name = docker.calls[0][docker.calls[0].index("--name") + 1]
    assert name.startswith("cerberus-build-")
    assert docker.calls[-1] == ["rm", "--force", "--volumes", name]


def git(folder: Path, *args: str) -> str:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    command = ["git", "-C", str(folder), *who, *args]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout  # noqa: S603


@pytest.fixture
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "repository"
    (path / "projects" / "minidb" / "src").mkdir(parents=True)
    (path / "projects" / "other").mkdir()
    (path / "projects" / "minidb" / "src" / "a.py").write_text("a")
    (path / "projects" / "other" / "secret.txt").write_text("s")
    git(path, "init", "--quiet", "--initial-branch=main")
    git(path, "add", "--all")
    git(path, "commit", "--quiet", "-m", "first")
    monkeypatch.setenv("CERBERUS_CONTENT_URL", path.as_uri())
    return path


async def archive_of_minidb() -> bytes:
    content = GitContent(load_settings())
    sources = {source.repo_path: source for source in await content.projects()}
    return await content.archive(sources["projects/minidb"])


# :::tst:::unit:::
def test_archive_holds_only_the_project_folder(repository: Path) -> None:
    with tarfile.open(fileobj=io.BytesIO(asyncio.run(archive_of_minidb()))) as archive:
        assert sorted(archive.getnames()) == ["src", "src/a.py"]


def test_archive_over_the_limit_is_refused(
    repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(content_module, "ARCHIVE_BYTES_MAX", 100)

    with pytest.raises(ProjectBuildError) as caught:
        asyncio.run(archive_of_minidb())

    assert "50 MiB" in str(caught.value.details["reason"])


def test_an_existing_image_is_not_built() -> None:
    docker = BuildDocker(present=True)

    image = asyncio.run(LocalBuild(docker, FakeContent()).prepare("minidb", SOURCE))

    assert (image.reference, image.image_id) == (REFERENCE, "sha256:1")
    assert [args[0] for args, _ in docker.calls] == ["image"]


def test_a_missing_image_is_built_from_the_archive() -> None:
    docker = BuildDocker()

    image = asyncio.run(LocalBuild(docker, FakeContent()).prepare("minidb", SOURCE))

    assert image.reference == REFERENCE
    args = ["build", "--progress=plain", "--tag", REFERENCE, "-"]
    assert docker.calls[1] == (args, b"the archive")


@pytest.mark.parametrize(
    ("build", "sentence"),
    [
        (CommandResult(code=1, stderr=b"x" * 5000 + b"the cause\x00"), "does not build"),
        (CommandResult(code=-9, timed_out=True), "longer than 15 minutes"),
    ],
)
def test_a_build_failure_gives_a_reason(build: CommandResult, sentence: str) -> None:
    with pytest.raises(ProjectBuildError) as caught:
        asyncio.run(LocalBuild(BuildDocker(build=build), FakeContent()).prepare("minidb", SOURCE))

    reason = str(caught.value.details["reason"])
    assert sentence in reason
    assert len(reason) <= 1000
    assert "\x00" not in reason


def test_an_unknown_inspect_failure_is_an_error() -> None:
    async def docker(
        args: list[str], limit_s: float = 60, *, stdin: bytes = b"", output_bytes_max: int = 0
    ) -> CommandResult:
        return CommandResult(code=1, stderr=b"something else")

    with pytest.raises(DockerFailedError):
        asyncio.run(LocalBuild(docker, FakeContent()).find("minidb", SOURCE))


def test_a_good_run_passes_without_network() -> None:
    docker = RunDocker()

    result = run(docker)

    assert (result.failure, result.test_count) == (None, 1)
    assert "--network none" in " ".join(docker.calls[0])
    assert [args[-1] for args in docker.calls if "cat" in args] == ["./reports/r.xml"]
    assert_removed(docker)


@pytest.mark.parametrize(
    ("docker", "sentence"),
    [
        (
            RunDocker(b"<s><testcase><failure/></testcase></s>"),
            "Tests that do not pass: 1.",
        ),
        (RunDocker(b"<s><testcase><skipped/></testcase></s>"), "Tests that do not pass: 1."),
        (RunDocker(test=CommandResult(code=2)), "stops with status 2."),
        (RunDocker(report=None), "writes no test"),
        (RunDocker(b"<s></s>"), "writes no test"),
        (RunDocker(b"<broken"), "cannot read the test report"),
        (RunDocker(test=CommandResult(code=124)), "The limit is 120 s."),
        (RunDocker(test=CommandResult(code=143)), "The limit is 120 s."),
        (RunDocker(test=CommandResult(code=-9, timed_out=True)), "The limit is 120 s."),
        (RunDocker(early_report=True), "report before the run"),
        (RunDocker(start=CommandResult(code=125)), "container does not start"),
    ],
)
def test_every_other_result_fails(docker: RunDocker, sentence: str) -> None:
    result = run(docker)

    assert result.failure is not None
    assert sentence in result.failure
    assert_removed(docker)


def test_the_container_is_removed_when_exec_raises() -> None:
    docker = RunDocker(raises=True)

    with pytest.raises(DockerUnavailableError):
        run(docker)

    assert_removed(docker)


def test_output_is_safe_to_store() -> None:
    result = CommandResult(code=1, stdout=b"\x1b[31mred\x00\xff\r\n", stderr=b"end\x07")

    assert failure_text("Bad.", result) == "Bad.\n[31mred�\n\nend"
    assert len(failure_text("Bad.", CommandResult(code=1, stdout=b"y" * 5000))) == 705


@pytest.mark.parametrize(
    ("order", "first", "status", "written"),
    [
        ("sequence", "true", 0, ["one", "two"]),
        ("sequence", "false", 1, []),
        ("parallel", "true", 0, ["one", "two"]),
        ("parallel", "false", 1, ["two"]),
    ],
)
def test_script_of_a_compound_task(
    tmp_path: Path, order: str, first: str, status: int, written: list[str]
) -> None:
    (tmp_path / "sub").mkdir()
    tasks = task_file(
        {"label": "one", "command": f"{first} && touch one  # note"},
        {
            "label": "two",
            "type": "process",
            "command": "touch",
            "args": ["${workspaceFolder}/two"],
            "options": {"cwd": "sub"},
        },
        {"label": "run-tests", "dependsOn": ["one", "two"], "dependsOrder": order},
    )

    script = script_for(tasks, "run-tests", str(tmp_path))
    shell = shutil.which("sh")
    assert shell
    done = subprocess.run([shell, "-c", script], check=False)  # noqa: S603

    assert done.returncode == status
    assert sorted(p.name for p in tmp_path.iterdir() if p.name in {"one", "two"}) == written
