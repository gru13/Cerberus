"""Intent: Read what the programs of a project write."""

import unicodedata
from typing import Literal

from defusedxml import DefusedXmlException, ElementTree
from pathspec import GitIgnoreSpec

from cerberus.platform.commands import CommandResult
from cerberus.platform.constants import MB
from cerberus.platform.docker import DockerRunner

REPORT_BYTES_MAX = 10 * MB
REPORTS_MAX = 100
OUTPUT_CHARS_MAX = 700
FAILURE_CHARS_MAX = 1000
FIND_ARGS = ["find", ".", "-type", "d", "(", "-name", "node_modules", "-o", "-name", ".venv", ")"]
FIND_ARGS += ["-prune", "-o", "-type", "f", "-name", "*.xml", "-print0"]

# ==================== DATA ====================


# :::sch:::
type Outcome = Literal["passed", "failed", "skipped"]


# ==================== HELPERS ====================


def _parse_report(data: bytes) -> list[Outcome] | None:
    """Return the result of each test, or None if the XML is not valid.

    Functional: A test with `failure` or `error` is failed; with `skipped`, skipped.
    Technical: defusedxml refuses entity tricks.
    """
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError, DefusedXmlException, LookupError, ValueError:
        return None
    outcomes: list[Outcome] = []
    for case in root.iter("testcase"):
        tags = {child.tag for child in case}
        outcome: Outcome = "skipped" if "skipped" in tags else "passed"
        if tags & {"failure", "error"}:
            outcome = "failed"
        outcomes.append(outcome)
    return outcomes


# ==================== CORE ====================


# :::bl:::
# safe to store
def failure_text(sentence: str, result: CommandResult | None = None) -> str:
    """Join one sentence and the end of the output of a program.

    Functional: The text is safe to store and to print.
    Technical: Replaces bad UTF-8, then drops each control character except the newline.
    Limits: The last 700 characters of the output; 1000 characters in all.
    Why: Postgres text cannot hold NUL, and escape codes can control a terminal.
    """
    data = b"" if result is None else result.stdout + b"\n" + result.stderr
    text = data.decode("utf-8", errors="replace")
    clean = "".join(c for c in text if c == "\n" or unicodedata.category(c) != "Cc")
    return f"{sentence}\n{clean.strip()[-OUTPUT_CHARS_MAX:]}".strip()[:FAILURE_CHARS_MAX]


# :::srv:::read:::
async def list_reports(
    docker: DockerRunner, container: str, workdir: str, pattern: str
) -> list[str] | None:
    """Return the report files below the workdir, or None if the list fails.

    Functional: Paths are relative to the workdir. Links are not followed.
    Technical: `find` runs in the container; the pattern is matched on the host.
    Errors: ProgramMissingError.
    """
    found = await docker(["exec", "-w", workdir, container, *FIND_ARGS])
    if found.code != 0 or found.truncated or found.timed_out:
        return None
    spec = GitIgnoreSpec.from_lines([pattern])
    paths = found.stdout.decode("utf-8", errors="replace").split("\0")
    return [path for path in paths if path and spec.match_file(path.removeprefix("./"))]


# :::srv:::read:::
async def read_reports(
    docker: DockerRunner, container: str, workdir: str, paths: list[str]
) -> list[Outcome] | None:
    """Read and join the tests of all report files, or None if one is not readable.

    Functional: One bad file makes the whole result bad.
    Technical: `cat` in the container, because the host cannot share files with Docker.
    Limits: 100 files; 10 MB for each file.
    Errors: ProgramMissingError.
    """
    if len(paths) > REPORTS_MAX:
        return None
    outcomes: list[Outcome] = []
    for path in paths:
        args = ["exec", "-w", workdir, container, "cat", path]
        done = await docker(args, output_bytes_max=REPORT_BYTES_MAX)
        bad = done.code != 0 or done.truncated or done.timed_out
        parsed = None if bad else _parse_report(done.stdout)
        if parsed is None:
            return None
        outcomes += parsed
    return outcomes
