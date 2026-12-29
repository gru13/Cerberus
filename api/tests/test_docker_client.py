"""Intent: Test the Docker client with a fake `docker` program."""

import asyncio
from pathlib import Path

import pytest

from cerberus.platform.commands import CommandResult
from cerberus.platform.docker import Docker, checked
from cerberus.platform.docker.errors import DockerFailedError, DockerUnavailableError

HOST = "unix:///fake/docker.sock"
NO_ANSWER = "failed to connect to the docker API at unix:///nowhere/docker.sock"


# :::tst:::hlp:::
def fake_docker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str) -> Docker:
    program = tmp_path / "docker"
    program.write_text(f"#!/bin/sh\n{script}\n")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    return Docker(HOST)


# :::tst:::unit:::
def test_passes_the_arguments_the_input_and_the_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    docker = fake_docker(tmp_path, monkeypatch, 'echo "$DOCKER_HOST|$*"; cat')

    result = asyncio.run(docker(["build", "-"], stdin=b"FROM scratch"))

    assert result.stdout == f"{HOST}|build -\nFROM scratch".encode()


@pytest.mark.parametrize("args", [["image", "inspect", "x"], ["build", "-"], ["run", "x"]])
def test_a_docker_that_does_not_answer_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    docker = fake_docker(tmp_path, monkeypatch, f"echo '{NO_ANSWER}' >&2; exit 1")

    with pytest.raises(DockerUnavailableError):
        asyncio.run(docker(args))


def test_the_same_text_from_exec_is_a_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    docker = fake_docker(tmp_path, monkeypatch, f"echo '{NO_ANSWER}' >&2; exit 1")

    result = asyncio.run(docker(["exec", "x", "true"]))

    assert result.code == 1


def test_checked_returns_a_good_result() -> None:
    result = CommandResult(code=0, stdout=b"done")

    assert checked(result, "build") is result


@pytest.mark.parametrize(
    ("result", "reason"),
    [
        (CommandResult(code=2, stderr=b"no such image\n"), "no such image"),
        (CommandResult(code=-9, timed_out=True), "The time limit is over."),
        (CommandResult(code=0, timed_out=True), "The time limit is over."),
    ],
)
def test_checked_refuses_a_failure(result: CommandResult, reason: str) -> None:
    with pytest.raises(DockerFailedError) as caught:
        checked(result, "build")

    assert caught.value.details == {"action": "build", "reason": reason}
