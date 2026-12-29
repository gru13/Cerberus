"""Intent: Run one program with limits."""

import asyncio
import contextlib
import os
import signal
from collections.abc import Mapping, Sequence

from pydantic import BaseModel, ConfigDict

from cerberus.platform.commands.errors import ProgramMissingError
from cerberus.platform.constants import KB, MB

OUTPUT_BYTES_MAX = MB
READ_BYTES = 64 * KB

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


async def _write_end(stream: asyncio.StreamWriter | None, data: bytes) -> None:
    """Write the input of a program, then close it.

    Functional: A program that closes its input early is no failure. No stream means no input.
    Technical: `drain` waits for the program to read, so the outputs must be read at the same time.
    """
    if stream is None:
        return
    with contextlib.suppress(BrokenPipeError, ConnectionResetError):
        stream.write(data)
        await stream.drain()
    stream.close()


async def _stop(process: asyncio.subprocess.Process) -> int:
    """Kill the program and its child programs, and return the exit code.

    Functional: A program that ended already is no failure. If the system refuses the kill,
        returns -SIGKILL at once, and the program can continue to run.
    Technical: Kills the process group, because git starts more programs.
    Why: AppArmor refuses signals to a snap program such as Docker. A wait then never ends.
    """
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except PermissionError:
        return -signal.SIGKILL
    return await process.wait()


# ==================== CORE ====================


# :::inf:::
# never outlives its limit
async def run_command(
    args: Sequence[str],
    limit_s: float,
    *,
    stdin: bytes = b"",
    environment: Mapping[str, str] | None = None,
    output_bytes_max: int = OUTPUT_BYTES_MAX,
) -> CommandResult:
    """Run one program and return its exit code and output.

    Functional: A failure of the program is a result, not an error; the caller reads `code`.
        `environment` adds variables to the environment of this process. The program reads
        `stdin` and then the end of the input; without `stdin`, it has no input.
        A program that the system does not let us kill gives `timed_out` and code -9.
    Technical: A list of arguments and no shell, so no input can become a command.
        Writes the input while it reads the outputs, so a full pipe cannot block both sides.
        The `finally` part also stops the program when the caller is cancelled.
    Limits: `limit_s` seconds, also for the writing of `stdin`; `output_bytes_max` bytes for each
        of stdout and stderr.
    Errors: ProgramMissingError.
    """
    try:
        process = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.PIPE if stdin else asyncio.subprocess.DEVNULL,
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
                _write_end(process.stdin, stdin),
                _read_end(process.stdout, out, output_bytes_max),
                _read_end(process.stderr, err, output_bytes_max),
                process.wait(),
            )
    except TimeoutError:
        timed_out = True
    finally:
        running = timed_out or process.returncode is None
        code = await _stop(process) if running else await process.wait()
    return CommandResult(
        code=code,
        stdout=bytes(out[-output_bytes_max:]),
        stderr=bytes(err[-output_bytes_max:]),
        truncated=max(len(out), len(err)) > output_bytes_max,
        timed_out=timed_out,
    )
