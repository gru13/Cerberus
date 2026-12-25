"""Intent: Run one program with limits."""

import asyncio
import contextlib
import os
import signal
from collections.abc import Mapping, Sequence

from pydantic import BaseModel, ConfigDict

from cerberus.platform.commands.errors import ProgramMissingError

OUTPUT_BYTES_MAX = 1024 * 1024
READ_BYTES = 65536

# ==================== DATA ====================


# :::sch:::out:::
class CommandResult(BaseModel):
    """The exit code of one program, with the end of its output."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: int
    stdout: bytes = b""
    stderr: bytes = b""
    truncated: bool = False
    timed_out: bool = False


# ==================== HELPERS ====================


async def _read_end(stream: asyncio.StreamReader, buffer: bytearray, bytes_max: int) -> None:
    """Read a stream to its end, and keep only the last part in the buffer.

    Functional: Keeps one byte more than the limit, to show that output was lost.
    Technical: Cuts the front of the buffer after each block, so the memory has a limit.
    """
    while chunk := await stream.read(READ_BYTES):
        buffer.extend(chunk)
        del buffer[: -(bytes_max + 1)]


async def _stop(process: asyncio.subprocess.Process) -> None:
    """Kill the program and its child programs.

    Functional: Returns when the program is gone. A program that ended already is no failure.
    Technical: Kills the process group, because git starts more programs.
    """
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    await process.wait()


# ==================== CORE ====================


# :::inf:::
# never outlives its limit
async def run_command(
    args: Sequence[str],
    limit_s: float,
    *,
    environment: Mapping[str, str] | None = None,
    output_bytes_max: int = OUTPUT_BYTES_MAX,
) -> CommandResult:
    """Run one program and return its exit code and output.

    Functional: A failure of the program is a result, not an error; the caller reads `code`.
        `environment` adds variables to the environment of this process.
    Technical: A list of arguments and no shell, so no input can become a command.
        The `finally` part also stops the program when the caller is cancelled.
    Limits: `limit_s` seconds; `output_bytes_max` bytes for each of stdout and stderr.
    Errors: ProgramMissingError.
    """
    try:
        process = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env={**os.environ, **(environment or {})},
            start_new_session=True,
        )
    except FileNotFoundError as exc:
        raise ProgramMissingError(details={"program": args[0]}) from exc
    assert process.stdout and process.stderr  # noqa: S101
    out, err = bytearray(), bytearray()
    timed_out = False
    try:
        async with asyncio.timeout(limit_s):
            await asyncio.gather(
                _read_end(process.stdout, out, output_bytes_max),
                _read_end(process.stderr, err, output_bytes_max),
                process.wait(),
            )
    except TimeoutError:
        timed_out = True
    finally:
        if timed_out or process.returncode is None:
            await _stop(process)
    return CommandResult(
        code=await process.wait(),
        stdout=bytes(out[-output_bytes_max:]),
        stderr=bytes(err[-output_bytes_max:]),
        truncated=max(len(out), len(err)) > output_bytes_max,
        timed_out=timed_out,
    )
