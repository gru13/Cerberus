"""Intent: Give each new project version of one sync a tested image."""

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from cerberus.config import LogLevel
from cerberus.platform.db import session_scope
from cerberus.platform.docker import DockerRunner
from cerberus.platform.identity.schemas import SeededIdentity
from cerberus.platform.interfaces import ProjectSource, RepositoryCommit
from cerberus.platform.logging import EntityRef, LogContext, log_context, log_event
from cerberus.projects.errors import ProjectBuildError
from cerberus.projects.image_tests import TestRun, run_image_tests
from cerberus.projects.images import LocalBuild
from cerberus.projects.models import ProjectVersion
from cerberus.projects.schemas import ProjectConfig, SyncedProject, SyncResult
from cerberus.projects.tasks import TaskFile
from cerberus.projects.versions import get_version, save_build

SERVICE = EntityRef(type="Service", id="sync")

# ==================== HELPERS ====================


def _log_build(level: LogLevel, event: str, msg: str, version: ProjectVersion) -> None:
    """Log one step of a build.

    Functional: The line never holds build output.
    Technical: The triple is the sync service and the version.
    """
    log_event(
        level=level,
        event=event,
        msg=msg,
        subject=SERVICE,
        predicate="builds",
        object_=EntityRef(type="ProjectVersion", id=str(version.id)),
    )


async def _build_and_test(
    docker: DockerRunner,
    images: LocalBuild,
    name: str,
    source: ProjectSource,
    version: ProjectVersion,
) -> tuple[str | None, TestRun]:
    """Prepare the image of a version and run its tests.

    Functional: Returns the image id and the test run. A build failure is a run with a failure.
    Technical: Only the fault of the project becomes a result; other errors go to the caller.
    Errors: ContentUnavailableError, DockerFailedError, DockerUnavailableError,
        ProgramMissingError.
    """
    try:
        image = await images.prepare(name, source)
    except ProjectBuildError as exc:
        return None, TestRun(failure=str(exc.details["reason"]))
    config = ProjectConfig.model_validate(version.config)
    tasks = TaskFile.model_validate(version.tasks)
    return image.image_id, await run_image_tests(docker, image.image_id, config, tasks)


async def _build_one(
    factory: async_sessionmaker[AsyncSession],
    docker: DockerRunner,
    images: LocalBuild,
    identity: SeededIdentity,
    item: SyncedProject,
) -> SyncedProject:
    """Build one project when it needs it, and save the result.

    Functional: A version with a bad file, or with a ready image, stays as it is.
    Technical: One short transaction reads and one writes; none is open during the build.
    Errors: ContentUnavailableError, DatabaseUnavailableError, DockerFailedError,
        DockerUnavailableError, ProgramMissingError.
    """
    async with session_scope(factory) as session:
        version = await get_version(session, identity.org_id, item.version_id)
    if version.config is None or version.tasks is None:
        return item
    commit = RepositoryCommit(repository=version.repo_url, commit_sha=version.commit_sha)
    source = ProjectSource(commit=commit, repo_path=version.repo_path)
    if version.status == "available" and await images.find(item.name, source):
        return item
    context = LogContext(
        org_id=str(identity.org_id),
        user_id=str(identity.user_id),
        project_version=str(version.id),
    )
    with log_context(context):
        _log_build("info", "project.build", "The sync builds the project image.", version)
        image_id, run = await _build_and_test(docker, images, item.name, source, version)
        async with session_scope(factory) as session:
            await save_build(session, identity.org_id, version.id, run, image_id)
        if run.failure is None:
            _log_build("info", "project.available", "The project is available.", version)
        else:
            _log_build("warning", "project.broken", "The project is broken.", version)
    if run.failure is not None:
        return item.model_copy(update={"status": "broken", "failure": run.failure})
    # A project that was broken only because of an earlier build is now different.
    status = "changed" if item.status == "broken" else item.status
    update = {"status": status, "failure": None, "test_count": run.test_count}
    return item.model_copy(update=update)


# ==================== CORE ====================


# :::srv:::flow:::
async def build_projects(
    factory: async_sessionmaker[AsyncSession],
    docker: DockerRunner,
    images: LocalBuild,
    identity: SeededIdentity,
    result: SyncResult,
) -> SyncResult:
    """Build and test each registered project that has no ready image.

    Functional: One project after another. A broken project does not stop the next one.
    Technical: Each project saves its result at once, so a next sync continues from there.
    Why: A failed build runs again at each sync, because it can fail for the network.
    Errors: ContentUnavailableError, DatabaseUnavailableError, DockerFailedError,
        DockerUnavailableError, ProgramMissingError.
    """
    built = []
    for item in result.projects:
        if item.status != "removed":
            item = await _build_one(factory, docker, images, identity, item)
        built.append(item)
    return SyncResult(projects=tuple(built))
