"""Intent: Define the data shapes of the projects module.

Why: ProjectConfig is a copy of the contract in cerberus-content (tools/validate), so the two
    repositories stay independent.
"""

import re
import uuid
from datetime import datetime
from typing import Annotated, Literal

from pathspec import GitIgnoreSpec
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints
from pydantic_core import PydanticCustomError

NAME_REGEX = r"^[a-z0-9]+(-[a-z0-9]+)*$"
NAME_CHARS_MAX = 50
# Safe characters only, so the path needs no quotes in a shell command.
WORKDIR_REGEX = r"^(/[A-Za-z0-9._-]+)+$"
ERROR_TYPE = "contract_rule"

# ==================== HELPERS ====================


def _pattern_problem(pattern: str) -> str | None:
    """Return why a pattern is not allowed, or None for a good pattern.

    Functional: Refuses empty patterns, `!`, `#`, backslashes, `..` parts, and bad syntax.
    Technical: Checks the text, then compiles it with the gitignore rules of pathspec.
    """
    if not pattern.strip():
        return "The pattern is empty."
    if pattern.startswith(("!", "#")):
        return "A pattern must not start with ! or #."
    if "\\" in pattern:
        return "A pattern must not contain a backslash."
    if ".." in pattern.split("/"):
        return "A pattern must not contain a .. part."
    try:
        GitIgnoreSpec.from_lines([pattern])
    except ValueError, re.error:
        return "The pattern does not have valid gitignore syntax."
    return None


def _check_pattern(pattern: str) -> str:
    """Refuse a pattern that breaks a pattern rule.

    Functional: Returns the pattern with no change when it is good.
    Technical: Raises a Pydantic error, so the field name goes into the report.
    """
    problem = _pattern_problem(pattern)
    if problem:
        raise PydanticCustomError(ERROR_TYPE, "{problem}", {"problem": problem})
    return pattern


def _check_workdir(workdir: str) -> str:
    """Refuse a `.` or `..` part, which the workdir pattern lets through.

    Functional: Returns the path with no change when it is good.
    Technical: Compares each part of the text; it does not look at the disk.
    """
    if {".", ".."} & set(workdir.split("/")):
        raise PydanticCustomError(ERROR_TYPE, "Do not use a . or .. part.")
    return workdir


# ==================== DATA ====================

type Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
type Pattern = Annotated[str, AfterValidator(_check_pattern)]
type VersionStatus = Literal["registered", "available", "broken"]
type SyncStatus = Literal["added", "changed", "removed", "broken", "unchanged"]


# :::sch:::in:::
class ProjectConfig(BaseModel):
    """The content of project.yaml."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    name: str = Field(pattern=NAME_REGEX, max_length=NAME_CHARS_MAX)
    title: Text
    description: Text
    languages: list[Text] = Field(min_length=1)
    tags: list[Text] = []
    editable: list[Pattern] = Field(min_length=1)
    readonly_extra: list[Pattern] = []
    grading_tests: list[Pattern] = []
    test_report: Pattern
    workdir: Annotated[str, AfterValidator(_check_workdir)] = Field(pattern=WORKDIR_REGEX)
    difficulty: int = Field(ge=1, le=5)
    preview_port: int | None = Field(default=None, ge=1024, le=65535)


# :::sch:::out:::
class SyncedProject(BaseModel):
    """What one sync does with one project."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    status: SyncStatus
    project_id: uuid.UUID
    version_id: uuid.UUID
    failure: str | None = None
    test_count: int | None = None


# :::sch:::out:::
class SyncResult(BaseModel):
    """Each project with its result, sorted by name."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    projects: tuple[SyncedProject, ...]


# :::sch:::out:::
class LatestVersion(BaseModel):
    """The newest version of one project."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: uuid.UUID
    version_no: int
    commit_sha: str
    status: VersionStatus
    failure: str | None
    repo_url: str
    repo_path: str
    test_count: int | None
    test_runtime_s: float | None
    built_at: datetime | None


# :::sch:::out:::
class ProjectSummary(BaseModel):
    """One project in the list. A broken config gives the name as title and no more."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: uuid.UUID
    name: str
    title: str
    description: str
    languages: list[str]
    tags: list[str]
    difficulty: int | None
    latest: LatestVersion


# :::sch:::out:::
class ProjectList(BaseModel):
    """Reply of the project list endpoint."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[ProjectSummary, ...]
