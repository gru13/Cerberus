"""Intent: Test the program runner with real programs."""

import asyncio
import os
import signal
import time

import pytest

from cerberus.platform.commands import CommandResult, run_command
from cerberus.platform.commands.errors import ProgramMissingError
from cerberus.platform.constants import MB

INPUT_BYTES = 8 * MB


# :::tst:::hlp:::
def shell(script: str, limit_s: float = 10, output_bytes_max: int = 100) -> CommandResult:
    return asyncio.run(
        run_command(
            ["sh", "-c", script],
            limit_s,
            environment={"GREETING": "hello"},
            output_bytes_max=output_bytes_max,
        )
    )


# :::tst:::unit:::
def test_gives_the_exit_code_and_both_outputs() -> None:
    result = shell('echo "$GREETING"; echo problem >&2; exit 3')

    assert result == CommandResult(code=3, stdout=b"hello\n", stderr=b"problem\n")


def test_keeps_only_the_end_of_a_long_output() -> None:
    result = shell("yes | head -c 500000; echo end")

    assert result.truncated
    assert len(result.stdout) == 100
    assert result.stdout.endswith(b"end\n")


def test_stops_the_program_and_its_children_at_the_limit() -> None:
    start = time.monotonic()
    # The child keeps the output open, so a kill of only `sh` would wait for it.
    result = shell("sleep 30 & sleep 30", limit_s=0.3)

    assert result.timed_out
    assert time.monotonic() - start < 5


def test_a_missing_program_is_an_error() -> None:
    with pytest.raises(ProgramMissingError) as caught:
        asyncio.run(run_command(["cerberus-no-such-program"], 1))

    assert caught.value.details == {"program": "cerberus-no-such-program"}


def test_stops_a_child_that_outlives_the_program() -> None:
    start = time.monotonic()
    result = shell("sleep 30 & echo $!", limit_s=0.3)

    assert result.timed_out
    assert time.monotonic() - start < 5
    # Signal 0 only asks if the process exists. A killed child can be a zombie for a moment.
    time.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.kill(int(result.stdout), 0)


def test_gives_a_large_input_to_the_program() -> None:
    # Both pipes fill many times, so a write before the reads would block.
    args = ["sh", "-c", "cat | tee /dev/stderr | wc -c"]
    result = asyncio.run(run_command(args, 30, stdin=b"x" * INPUT_BYTES))

    assert result.code == 0
    assert not result.timed_out
    assert result.stdout.strip() == str(INPUT_BYTES).encode()


def test_a_program_that_ignores_its_input_is_no_failure() -> None:
    result = asyncio.run(run_command(["true"], 10, stdin=b"x" * INPUT_BYTES))

    assert result == CommandResult(code=0)


def test_the_limit_covers_the_writing_of_the_input() -> None:
    result = asyncio.run(run_command(["sleep", "30"], 0.3, stdin=b"x" * INPUT_BYTES))

    assert result.timed_out
    assert result.code == -signal.SIGKILL


@pytest.mark.parametrize("cancel", [False, True])
def test_a_refused_kill_does_not_wait(monkeypatch: pytest.MonkeyPatch, cancel: bool) -> None:
    kill_group = os.killpg
    refused: list[int] = []

    def refuse(group: int, _signal: int) -> None:
        refused.append(group)
        raise PermissionError

    async def scenario() -> None:
        task = asyncio.create_task(run_command(["sleep", "30"], 30 if cancel else 0.3))
        try:
            if cancel:
                await asyncio.sleep(0.3)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await asyncio.wait_for(task, 5)
            else:
                result = await asyncio.wait_for(task, 5)
                assert result == CommandResult(code=-signal.SIGKILL, timed_out=True)
        finally:
            # Kill the real program while the loop can still see its end.
            for group in refused:
                kill_group(group, signal.SIGKILL)
            await asyncio.sleep(0.2)

    monkeypatch.setattr("cerberus.platform.commands.runner.os.killpg", refuse)
    start = time.monotonic()
    asyncio.run(scenario())

    assert refused
    assert time.monotonic() - start < 5
