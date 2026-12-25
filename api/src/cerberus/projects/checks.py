"""Intent: Check the two files that make a folder a project."""

import json
import re
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from cerberus.platform.interfaces import ProjectSource
from cerberus.projects.content import GitContent
from cerberus.projects.errors import ContentInvalidError
from cerberus.projects.schemas import NAME_CHARS_MAX, NAME_REGEX, ProjectConfig
from cerberus.projects.tasks import TaskFile

CONFIG_FILE = "project.yaml"
TASKS_FILE = ".vscode/tasks.json"
PROBLEMS_MAX = 5
FAILURE_CHARS_MAX = 1000

# ==================== DATA ====================


# :::sch:::out:::
class CheckedProject(BaseModel):
    """One folder after its checks. `failure` is None when both files are valid."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    config: dict[str, Any] | None = None
    tasks: dict[str, Any] | None = None
    failure: str | None = None


# ==================== HELPERS ====================


def _problems(file: str, error: ValidationError) -> str:
    """Name the file, the keys, and the reasons.

    Functional: The text holds no file content.
    Technical: Joins the location and message of each Pydantic error.
    Limits: 5 errors; 1000 characters.
    """
    found = [
        f"{'.'.join(str(part) for part in item['loc']) or 'file'}: {item['msg']}"
        for item in error.errors()[:PROBLEMS_MAX]
    ]
    return f"{file}: {'; '.join(found)}"[:FAILURE_CHARS_MAX]


def _name_of(data: object, folder: str) -> str:
    """Return the name in the data when it is valid, else the folder name.

    Functional: A broken project still has a name; one leading `_` is not part of it.
    Technical: The same pattern and length as the `name` field of ProjectConfig.
    Errors: ContentInvalidError (neither is a valid name).
    """
    given = data.get("name") if isinstance(data, dict) else None
    for name in (given, folder.removeprefix("_")):
        if isinstance(name, str) and len(name) <= NAME_CHARS_MAX and re.match(NAME_REGEX, name):
            return name
    raise ContentInvalidError(details={"folder": folder[:100], "reason": "The name is not valid."})


def _parse_config(data: bytes | None) -> tuple[object, ProjectConfig | str]:
    """Parse project.yaml into the raw data, and the model or the reason.

    Functional: The raw data gives the name also when other keys are wrong.
    Technical: `yaml.safe_load`, then Pydantic. The parser also raises ValueError.
    Limits: The caller gives at most 64 KiB.
    """
    if data is None:
        return None, f"{CONFIG_FILE}: The file does not exist or is too large."
    try:
        raw = yaml.safe_load(data.decode("utf-8"))
        return raw, ProjectConfig.model_validate(raw)
    except ValidationError as exc:
        return raw, _problems(CONFIG_FILE, exc)
    except yaml.YAMLError, ValueError, RecursionError:
        return None, f"{CONFIG_FILE}: The file is not valid YAML."


def _parse_tasks(data: bytes | None) -> TaskFile | str:
    """Parse tasks.json into the model, or the reason.

    Functional: Accepts plain JSON with the supported keys only.
    Technical: `json.loads`, then Pydantic.
    Limits: The caller gives at most 64 KiB.
    """
    if data is None:
        return f"{TASKS_FILE}: The file does not exist or is too large."
    try:
        return TaskFile.model_validate(json.loads(data.decode("utf-8")))
    except ValidationError as exc:
        return _problems(TASKS_FILE, exc)
    except ValueError, RecursionError:
        return f"{TASKS_FILE}: The file is not plain JSON."


# ==================== CORE ====================


# :::srv:::read:::
async def check_project(content: GitContent, source: ProjectSource) -> CheckedProject:
    """Read and check the files of one project folder at one commit.

    Functional: A bad file gives a failure text, not an error.
    Technical: Reads both files from git, then validates each one.
    Errors: ContentInvalidError (no valid project name), ProgramMissingError.
    """
    commit = source.commit.commit_sha
    raw, config = _parse_config(await content.read(commit, f"{source.repo_path}/{CONFIG_FILE}"))
    tasks = _parse_tasks(await content.read(commit, f"{source.repo_path}/{TASKS_FILE}"))
    failures = [problem for problem in (config, tasks) if isinstance(problem, str)]
    return CheckedProject(
        name=_name_of(raw, source.repo_path.rpartition("/")[2]),
        config=None if isinstance(config, str) else config.model_dump(mode="json"),
        tasks=None
        if isinstance(tasks, str)
        else tasks.model_dump(mode="json", by_alias=True, exclude_unset=True),
        failure="\n".join(failures)[:FAILURE_CHARS_MAX] or None,
    )
