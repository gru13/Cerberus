"""Intent: Read the content repository through a bare git copy."""

import base64

from cerberus.config import Settings
from cerberus.platform.commands import CommandResult, run_command
from cerberus.platform.commands.runner import OUTPUT_BYTES_MAX
from cerberus.platform.constants import KB, MB
from cerberus.platform.interfaces import ProjectSource, RepositoryCommit
from cerberus.projects.errors import (
    ContentInvalidError,
    ContentUnavailableError,
    ProjectBuildError,
)

LOCAL_REF = "refs/cerberus/main"
GIT_SECONDS_MAX = 120
FILE_BYTES_MAX = 64 * KB
ARCHIVE_BYTES_MAX = 50 * MB
PROJECTS_PATH = "projects"
REASON_CHARS_MAX = 500

# ==================== HELPERS ====================


def _reason(result: CommandResult) -> str:
    """Return the end of the message of a git command that fails."""
    if result.timed_out:
        return "The time limit is over."
    return result.stderr.decode("utf-8", errors="replace").strip()[-REASON_CHARS_MAX:]


# ==================== CORE ====================


# :::prv:::
# never checks out
class GitContent:
    """The projects of one content repository (the ContentSource of local mode)."""

    def __init__(self, settings: Settings) -> None:
        """Keep the URL, the token, and the folder of the bare copy."""
        self._url = settings.content_url
        self._token = settings.content_token
        self._git_dir = settings.data_dir / "content"

    async def _git(
        self,
        *args: str,
        environment: dict[str, str] | None = None,
        output_bytes_max: int = OUTPUT_BYTES_MAX,
    ) -> CommandResult:
        """Run one git command on the bare copy.

        Functional: A command that fails is a result.
        Technical: A list of arguments and no shell.
        Limits: 120 s; 1 MB of output, if the caller gives no other limit.
        Errors: ProgramMissingError.
        """
        return await run_command(
            ["git", f"--git-dir={self._git_dir}", *args],
            GIT_SECONDS_MAX,
            environment=environment,
            output_bytes_max=output_bytes_max,
        )

    def _fetch_environment(self) -> dict[str, str]:
        """Return the variables of a fetch.

        Functional: Git never asks for input, follows no redirect, and uses known protocols.
        Technical: The token goes in a header through the environment, never in an argument.
        """
        config = [("http.followRedirects", "false")]
        if self._token is not None:
            pair = f"x-access-token:{self._token.get_secret_value()}"
            basic = base64.b64encode(pair.encode()).decode("ascii")
            config.append((f"http.{self._url}.extraHeader", f"Authorization: Basic {basic}"))
        environment = {
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ALLOW_PROTOCOL": "https:ssh:file",
            "GIT_CONFIG_COUNT": str(len(config)),
        }
        for number, (key, value) in enumerate(config):
            environment[f"GIT_CONFIG_KEY_{number}"] = key
            environment[f"GIT_CONFIG_VALUE_{number}"] = value
        return environment

    async def fetch(self) -> str:
        """Fetch the main branch and return its commit.

        Functional: A failure changes nothing in the database.
        Technical: Makes the bare copy on first use, then fetches into one private ref.
        Errors: ContentUnavailableError, ProgramMissingError.
        """
        self._git_dir.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        steps = [
            await self._git("init", "--bare", "--quiet"),
            await self._git(
                "fetch",
                "--no-tags",
                "--quiet",
                "--end-of-options",
                self._url,
                f"+refs/heads/main:{LOCAL_REF}",
                environment=self._fetch_environment(),
            ),
            await self._git("rev-parse", "--verify", f"{LOCAL_REF}^{{commit}}"),
        ]
        for result in steps:
            if result.code != 0:
                raise ContentUnavailableError(details={"reason": _reason(result)})
        return steps[-1].stdout.decode("ascii").strip()

    async def folders(self, commit_sha: str) -> list[str]:
        """Return the names of the project folders of a commit.

        Functional: Files beside the folders do not count.
        Technical: `git ls-tree -z`, so any file name stays whole.
        Errors: ContentInvalidError (no `projects` folder, or a name that is not UTF-8).
        """
        result = await self._git("ls-tree", "-z", f"{commit_sha}:{PROJECTS_PATH}")
        if result.code != 0 or result.truncated:
            raise ContentInvalidError(details={"reason": "The folder projects/ is not readable."})
        names = []
        try:
            for entry in result.stdout.decode("utf-8").split("\0"):
                info, _, name = entry.partition("\t")
                if " tree " in info:
                    names.append(name)
        except UnicodeDecodeError as exc:
            raise ContentInvalidError(details={"reason": "A folder name is not UTF-8."}) from exc
        return names

    async def read(self, commit_sha: str, path: str) -> bytes | None:
        """Return one file of a commit, or None when it is missing or too large.

        Functional: Reads from the git objects; a link gives only its target text.
        Technical: `git cat-file` checks the size first, then gives the content.
        Limits: 64 KB.
        """
        size = await self._git("cat-file", "-s", f"{commit_sha}:{path}")
        if size.code != 0 or int(size.stdout) > FILE_BYTES_MAX:
            return None
        result = await self._git("cat-file", "blob", f"{commit_sha}:{path}")
        return result.stdout if result.code == 0 else None

    async def tree_id(self, commit_sha: str, path: str) -> str | None:
        """Return the git id of a folder, or None when the commit or folder is not here."""
        result = await self._git("rev-parse", "--verify", "--quiet", f"{commit_sha}:{path}")
        return result.stdout.decode("ascii").strip() if result.code == 0 else None

    async def archive(self, source: ProjectSource) -> bytes:
        """Return one project folder of a commit as a tar archive.

        Functional: Holds only this folder, never `.git` or a different project.
        Technical: `git archive` of the folder tree, so paths start at the project root.
        Limits: 50 MB.
        Errors: ProjectBuildError (too large), ContentUnavailableError, ProgramMissingError.
        """
        tree = f"{source.commit.commit_sha}:{source.repo_path}"
        result = await self._git(
            "archive", "--format=tar", tree, output_bytes_max=ARCHIVE_BYTES_MAX
        )
        if result.code != 0 or result.timed_out:
            raise ContentUnavailableError(details={"reason": _reason(result)})
        if result.truncated:
            reason = "The project folder is larger than 50 MB."
            raise ProjectBuildError(details={"reason": reason})
        return result.stdout

    async def projects(self) -> tuple[ProjectSource, ...]:
        """Fetch, then return every project folder at the newest commit.

        Functional: The sync decides which folders changed.
        Technical: One fetch and one list; it reads no project file.
        Errors: ContentUnavailableError, ContentInvalidError, ProgramMissingError.
        """
        commit = RepositoryCommit(repository=self._url, commit_sha=await self.fetch())
        return tuple(
            ProjectSource(commit=commit, repo_path=f"{PROJECTS_PATH}/{folder}")
            for folder in await self.folders(commit.commit_sha)
        )
