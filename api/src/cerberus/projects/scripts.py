"""Intent: Turn the tasks file into shell scripts.

Why: This is a copy of the script builder in cerberus-content (tools/validate).
"""

import shlex
from graphlib import TopologicalSorter
from pathlib import PurePosixPath
from typing import Literal

from cerberus.projects.tasks import WORKDIR_VARIABLE, Task, TaskFile

type RequiredLabel = Literal["run-project", "run-tests"]

# ==================== HELPERS ====================


def _command_script(task: Task, workdir: str) -> str:
    """Make the subshell that runs the command of one task.

    Functional: Runs in the cwd of the task; a `cd` failure stops the command.
    Technical: A shell command goes in as it is; `shlex.quote` protects all other words.
    Why: The newlines keep a `;` or a `#` in the command inside the subshell.
    """
    command = (task.command or "").replace(WORKDIR_VARIABLE, workdir)
    words = [shlex.quote(command) if task.type == "process" else command]
    words += [shlex.quote(arg.replace(WORKDIR_VARIABLE, workdir)) for arg in task.args]
    cwd = (task.options.cwd if task.options else None) or workdir
    cwd = str(PurePosixPath(workdir) / cwd.replace(WORKDIR_VARIABLE, workdir))
    return f"(\ncd {shlex.quote(cwd)} || exit 1\n{' '.join(words)}\n)"


def _compound_script(task: Task, parts: list[str]) -> str:
    """Make the subshell that runs the dependencies of one task.

    Functional: A sequence stops at a failure. Parallel parts all finish; one failure fails all.
    Technical: Sequence joins with `&&`. Parallel starts jobs, then waits for each process id.
    """
    if task.depends_order == "sequence":
        return "(\n" + " && ".join(parts) + "\n)"
    starts = "".join(f'{part} &\npids="$pids $!"\n' for part in parts)
    waits = 'status=0\nfor pid in $pids; do wait "$pid" || status=1; done\nexit "$status"'
    return f'(\npids=""\n{starts}{waits}\n)'


# ==================== CORE ====================


# :::bl:::
def script_for(tasks: TaskFile, label: RequiredLabel, workdir: str) -> str:
    """Make the POSIX sh script that runs one task and its dependencies.

    Functional: The exit status of the script is the result of the task.
    Technical: Builds each script after its dependencies, so it needs no recursion.
    """
    by_label = {task.label: task for task in tasks.tasks}
    scripts: dict[str, str] = {}
    order = TopologicalSorter({task.label: task.dependencies for task in tasks.tasks})
    for name in order.static_order():
        task = by_label[name]
        if task.command is None:
            script = _compound_script(task, [scripts[part] for part in task.dependencies])
        else:
            script = _command_script(task, workdir)
        scripts[name] = script
    return scripts[label] + "\n"
