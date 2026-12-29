"""Intent: Run the tests of a project image in a throwaway container."""

import asyncio
import time
from secrets import token_hex

from pydantic import BaseModel, ConfigDict

from cerberus.platform.docker import DockerRunner, checked
from cerberus.projects.reports import Outcome, failure_text, list_reports, read_reports
from cerberus.projects.schemas import ProjectConfig
from cerberus.projects.scripts import script_for
from cerberus.projects.tasks import TaskFile

CONTAINER_PREFIX = "cerberus-build-"
# The container stops by itself after this time, if Cerberus cannot remove it.
CONTAINER_SECONDS_MAX = 600
TEST_SECONDS_MAX = 120
KILL_SECONDS = 5
# Longer than the limit in the container, so that limit acts first.
CLIENT_SECONDS_MAX = TEST_SECONDS_MAX + KILL_SECONDS + 25
# GNU `timeout` gives 124, or 137 after -k. BusyBox `timeout` gives 143.
STOPPED_CODES = frozenset({124, 137, 143})

# ==================== DATA ====================


# :::sch:::out:::
class TestRun(BaseModel):
    """The result of one test run; `failure` is None when the run passes."""

    __test__ = False  # Stops pytest from reading this class as a test.
    model_config = ConfigDict(extra="forbid", frozen=True)

    failure: str | None
    test_count: int = 0
    runtime_s: float = 0


# ==================== HELPERS ====================


def _problem(code: int, outcomes: list[Outcome] | None) -> str | None:
    """Return why a finished run does not pass, or None.

    Functional: Pass needs exit 0, a readable report, one test or more, and all passed.
    Technical: Checks the exit status first, then the report.
    """
    if code != 0:
        return f"The test command stops with status {code}."
    if outcomes is None:
        return "Cerberus cannot read the test report."
    if not outcomes:
        return "The run writes no test in a JUnit report."
    not_passed = sum(1 for outcome in outcomes if outcome != "passed")
    if not_passed:
        return f"Tests that do not pass: {not_passed}."
    return None


async def _test_in(
    docker: DockerRunner, container: str, config: ProjectConfig, script: str
) -> TestRun:
    """Run the test script in a container that runs, then judge the result.

    Functional: A report that is there before the run fails, because it looks like a result.
    Technical: `timeout` runs in the container, because the host can refuse to stop a client.
    Limits: 120 s for the tests, then 5 s before the kill signal.
    Errors: ProgramMissingError.
    """
    workdir = config.workdir
    before = await list_reports(docker, container, workdir, config.test_report)
    if before is None:
        return TestRun(failure="Cerberus cannot list the files of the project.")
    if before:
        return TestRun(failure="The image holds a test report before the run.")
    limit = ["timeout", "-k", str(KILL_SECONDS), str(TEST_SECONDS_MAX)]
    start = time.monotonic()
    args = ["exec", "-w", workdir, container, *limit, "sh", "-c", script]
    done = await docker(args, CLIENT_SECONDS_MAX)
    runtime_s = time.monotonic() - start
    if done.timed_out or done.code in STOPPED_CODES:
        sentence = f"The test command is stopped. The limit is {TEST_SECONDS_MAX} s."
        return TestRun(failure=failure_text(sentence, done), runtime_s=runtime_s)
    paths = await list_reports(docker, container, workdir, config.test_report)
    outcomes = None if paths is None else await read_reports(docker, container, workdir, paths)
    problem = _problem(done.code, outcomes)
    return TestRun(
        failure=None if problem is None else failure_text(problem, done),
        test_count=len(outcomes or []),
        runtime_s=runtime_s,
    )


# ==================== CORE ====================


# :::srv:::flow:::
# always removes the container
async def run_image_tests(
    docker: DockerRunner, image_id: str, config: ProjectConfig, tasks: TaskFile
) -> TestRun:
    """Run `run-tests` one time in a new container of the image.

    Functional: The container has no network. A run that does not pass gives a failure text.
    Technical: The name is chosen first, so the `finally` part can remove a half start.
        `sleep` keeps the container alive. `shield` lets the removal end after a cancel.
    Limits: 600 s life of the container; 120 s for the tests.
    Errors: DockerFailedError (the container cannot be removed), DockerUnavailableError,
        ProgramMissingError.
    """
    script = script_for(tasks, "run-tests", config.workdir)
    name = f"{CONTAINER_PREFIX}{token_hex(6)}"
    options = ["--detach", "--init", "--rm", "--network", "none", "--name", name]
    command = ["--entrypoint", "sleep", image_id, str(CONTAINER_SECONDS_MAX)]
    try:
        started = await docker(["run", *options, *command])
        if started.code != 0 or started.timed_out:
            return TestRun(failure=failure_text("The container does not start.", started))
        return await _test_in(docker, name, config, script)
    finally:
        removed = await asyncio.shield(docker(["rm", "--force", "--volumes", name]))
        checked(removed, "rm")
