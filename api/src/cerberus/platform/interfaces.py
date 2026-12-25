"""Intent: Define the provider interfaces that other modules implement."""

from pathlib import Path
from typing import Protocol, runtime_checkable
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

# ==================== DATA ====================


# :::sch:::
class RepositoryCommit(BaseModel):
    """One commit of one content repository."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    repository: str
    commit_sha: str = Field(pattern=r"^[0-9a-f]{40}$")


# :::sch:::
class ProjectSource(BaseModel):
    """One project at one commit; `path` is the checked-out project folder."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    project: str
    commit: RepositoryCommit
    path: Path


# :::sch:::
class ProjectImage(BaseModel):
    """One container image of a project."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reference: str
    image_id: str


# :::sch:::in:::
class RunPackage(BaseModel):
    """Everything that a run needs (story 3.10.3)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    project_version_id: UUID
    image: ProjectImage
    patches: tuple[str, ...]
    reports: tuple[str, ...]
    editable: tuple[str, ...]
    readonly: tuple[str, ...]


# :::sch:::out:::
class ContentChanges(BaseModel):
    """The current commit of each repository and the projects that changed."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    commits: tuple[RepositoryCommit, ...]
    changed: tuple[ProjectSource, ...]


# :::sch:::out:::
class SandboxSession(BaseModel):
    """One sandbox that belongs to one run."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    session_id: str
    run_id: UUID


# :::sch:::out:::
class ExecResult(BaseModel):
    """The exit code and output of one command in a sandbox."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    exit_code: int
    stdout: bytes
    stderr: bytes


# ==================== INTERFACES ====================


@runtime_checkable
class ContentSource(Protocol):
    """Give the projects of one repository (local) or many repositories (hosted)."""

    async def changes(self, synced: tuple[RepositoryCommit, ...]) -> ContentChanges:
        """Fetch, then return what changed after the synced commits.

        An empty `synced` gives every project.
        """
        ...


@runtime_checkable
class ImageProvider(Protocol):
    """Give the image of a project: local mode builds it, hosted mode pulls it."""

    async def prepare(self, source: ProjectSource) -> ProjectImage:
        """Make the image of the project ready and return it."""
        ...


@runtime_checkable
class SandboxExecutor(Protocol):
    """Control the sandboxes of runs (story 4.1.1).

    TODO(#395): add snapshot when the owner decides its scope.
    """

    async def create(self, run_id: UUID, package: RunPackage) -> SandboxSession:
        """Start a sandbox for the run from its package."""
        ...

    async def exec(self, session_id: str, command: tuple[str, ...], limit_s: float) -> ExecResult:
        """Run one command in the sandbox, for at most `limit_s` seconds."""
        ...

    async def stop(self, session_id: str) -> None:
        """Stop the sandbox."""
        ...

    async def destroy(self, session_id: str) -> None:
        """Remove the sandbox."""
        ...
