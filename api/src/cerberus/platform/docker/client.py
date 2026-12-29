"""Intent: Run Docker commands against the configured Docker host.

Why: The `docker` program does all that we need, so Cerberus has no Docker library.
"""

from typing import Protocol

from cerberus.config import Settings
from cerberus.platform.commands import CommandResult, run_command
from cerberus.platform.commands.runner import OUTPUT_BYTES_MAX
from cerberus.platform.docker.errors import DockerFailedError, DockerUnavailableError

COMMAND_SECONDS_MAX = 60
REASON_CHARS_MAX = 500
# Docker prints one of these when its service does not answer.
UNAVAILABLE_TEXTS = (
    "cannot connect to the docker daemon",
    "failed to connect to the docker api",
    "error during connect",
    "permission denied while trying to connect",
)

# ==================== INTERFACES ====================


class DockerRunner(Protocol):
    """Run one Docker command; tests use a fake."""

    async def __call__(
        self,
        args: list[str],
        limit_s: float = COMMAND_SECONDS_MAX,
        *,
        stdin: bytes = b"",
        output_bytes_max: int = OUTPUT_BYTES_MAX,
    ) -> CommandResult:
        """Run `docker <args>` and return its result, also when the command fails."""
        ...


# ==================== CORE ====================


# :::prv:::
class Docker:
    """The Docker commands of one Docker host."""

    def __init__(self, docker_host: str) -> None:
        """Keep the address of the Docker service."""
        self._docker_host = docker_host

    async def __call__(
        self,
        args: list[str],
        limit_s: float = COMMAND_SECONDS_MAX,
        *,
        stdin: bytes = b"",
        output_bytes_max: int = OUTPUT_BYTES_MAX,
    ) -> CommandResult:
        """Run `docker <args>` and return its result.

        Functional: A command that fails is a result. A Docker that does not answer is an error.
        Technical: Docker has no exit code for "not reachable", so this reads its message.
        Limits: `limit_s` seconds; `output_bytes_max` bytes for each of stdout and stderr.
        Errors: ProgramMissingError, DockerUnavailableError.
        """
        result = await run_command(
            ["docker", *args],
            limit_s,
            stdin=stdin,
            environment={"DOCKER_HOST": self._docker_host},
            output_bytes_max=output_bytes_max,
        )
        message = result.stderr.decode("utf-8", errors="replace").lower()
        # Why: `exec` passes on the messages of a learner program, which can hold any text.
        ours = args[0] != "exec"
        if ours and result.code != 0 and any(text in message for text in UNAVAILABLE_TEXTS):
            raise DockerUnavailableError
        return result


# :::fac:::
def docker_client(settings: Settings) -> Docker:
    """Build the Docker client of the configured Docker host."""
    return Docker(settings.docker_host)


# :::bl:::
def checked(result: CommandResult, action: str) -> CommandResult:
    """Return the result of a command that must succeed.

    Functional: A failure or a timeout becomes an error that names the action and the reason.
    Technical: Keeps only the end of stderr.
    Errors: DockerFailedError.
    """
    if result.code == 0 and not result.timed_out:
        return result
    reason = result.stderr.decode("utf-8", errors="replace").strip()[-REASON_CHARS_MAX:]
    if result.timed_out:
        reason = "The time limit is over."
    raise DockerFailedError(details={"action": action, "reason": reason})
