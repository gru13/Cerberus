"""Intent: Give the sync tests a Docker that needs no Docker service."""

import pytest

from cerberus.platform.commands import CommandResult
from cerberus.platform.docker.errors import DockerUnavailableError

PASSED = b'<testsuite><testcase name="t"/></testsuite>'
FAILED = b'<testsuite><testcase name="t"><failure/></testcase></testsuite>'


# :::tst:::hlp:::
# knows projects by name
class FakeDocker:
    """A DockerRunner that keeps images in a set; a test sets which project fails."""

    def __init__(self) -> None:
        self.images: set[str] = set()
        self.builds: list[str] = []
        self.bad_builds: set[str] = set()
        self.failing_tests: set[str] = set()
        self.down_for: set[str] = set()
        self.down = False
        self._containers: dict[str, str] = {}
        self._ran: set[str] = set()

    async def __call__(
        self,
        args: list[str],
        limit_s: float = 60,
        *,
        stdin: bytes = b"",
        output_bytes_max: int = 0,
    ) -> CommandResult:
        if self.down:
            raise DockerUnavailableError
        if args[0] == "image":
            if args[-1] not in self.images:
                return CommandResult(code=1, stderr=b"Error: No such image")
            name = args[-1].removeprefix("cerberus-proj-").partition(":")[0]
            return CommandResult(code=0, stdout=f"sha256:{name}".encode())
        if args[0] == "build":
            return self._build(args[-2])
        if args[0] == "run":
            self._containers[args[args.index("--name") + 1]] = args[-2].removeprefix("sha256:")
        if args[0] != "exec":
            return CommandResult(code=0)
        container = args[3]
        if "find" in args:
            found = b"./reports/r.xml\0" if container in self._ran else b""
            return CommandResult(code=0, stdout=found)
        if "cat" in args:
            failing = self._containers[container] in self.failing_tests
            return CommandResult(code=0, stdout=FAILED if failing else PASSED)
        self._ran.add(container)
        return CommandResult(code=0)

    def _build(self, reference: str) -> CommandResult:
        name = reference.removeprefix("cerberus-proj-").partition(":")[0]
        if name in self.down_for:
            raise DockerUnavailableError
        self.builds.append(name)
        if name in self.bad_builds:
            return CommandResult(code=1, stderr=b"the-build-output")
        self.images.add(reference)
        return CommandResult(code=0)


def install(monkeypatch: pytest.MonkeyPatch) -> FakeDocker:
    fake = FakeDocker()
    monkeypatch.setattr("cerberus.projects.sync.docker_client", lambda settings: fake)
    return fake
