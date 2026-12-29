"""Intent: Bring the projects in the database up to the content repository."""

import fcntl
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from cerberus.config import Settings
from cerberus.platform.db import create_database_engine, create_session_factory, session_scope
from cerberus.platform.docker import docker_client
from cerberus.platform.errors import HostedModeError
from cerberus.platform.identity.errors import IdentityMissingError
from cerberus.platform.identity.schemas import SeededIdentity
from cerberus.platform.identity.service import seed_identity
from cerberus.platform.interfaces import ProjectSource
from cerberus.platform.logging import EntityRef, LogContext, log_context, log_event
from cerberus.platform.providers import identity_seed
from cerberus.projects.builds import SERVICE, build_projects
from cerberus.projects.checks import check_project
from cerberus.projects.content import GitContent
from cerberus.projects.errors import ContentInvalidError, SyncBusyError
from cerberus.projects.images import LocalBuild
from cerberus.projects.models import Project
from cerberus.projects.schemas import SyncedProject, SyncResult
from cerberus.projects.versions import newest_version, sync_project

# ==================== HELPERS ====================


@contextmanager
def _sync_lock(data_dir: Path) -> Generator[None]:
    """Let only one sync run at a time.

    Functional: A second sync fails at once. The system frees the lock when a process ends.
    Technical: `flock` on <data_dir>/content.lock.
    Errors: SyncBusyError.
    """
    data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (data_dir / "content.lock").open("ab") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SyncBusyError from exc
        yield


# ==================== CORE ====================


# :::srv:::write:::
async def _register(
    session: AsyncSession,
    identity: SeededIdentity,
    content: GitContent,
    sources: tuple[ProjectSource, ...],
) -> SyncResult:
    """Bring the projects of the organization up to the fetched commit.

    Functional: A project that the repository lost gets `removed`; its versions stay.
    Technical: The caller owns the one transaction.
    Errors: ContentInvalidError (also two folders with one project name).
    """
    query = select(Project).where(Project.org_id == identity.org_id)
    known = {project.name: project for project in await session.scalars(query)}
    synced: dict[str, SyncedProject] = {}
    for source in sources:
        checked = await check_project(content, source)
        if checked.name in synced:
            raise ContentInvalidError(details={"reason": "Two folders have one project name."})
        project = known.get(checked.name)
        if project is None:
            project = Project(
                org_id=identity.org_id,
                user_id=identity.user_id,
                name=checked.name,
                removed=False,
            )
            session.add(project)
            await session.flush()
        synced[checked.name] = await sync_project(session, content, project, source, checked)
    for name, project in known.items():
        if name not in synced and not project.removed:
            project.removed = True
            newest = await newest_version(session, project)
            if newest is not None:
                synced[name] = SyncedProject(
                    name=name, status="removed", project_id=project.id, version_id=newest.id
                )
    return SyncResult(projects=tuple(synced[name] for name in sorted(synced)))


def _log_registered(identity: SeededIdentity, result: SyncResult) -> None:
    """Log each project that the registration changes.

    Functional: Runs after the commit, so no line reports a change that did not happen.
    Technical: An unchanged project has no line.
    """
    with log_context(LogContext(org_id=str(identity.org_id), user_id=str(identity.user_id))):
        for item in result.projects:
            if item.status == "unchanged":
                continue
            removed = item.status == "removed"
            with log_context(LogContext(project_version=str(item.version_id))):
                log_event(
                    level="warning" if item.status == "broken" else "info",
                    event=f"project.{item.status}",
                    msg=f"The project is {item.status}.",
                    subject=SERVICE,
                    predicate="retires" if removed else "creates",
                    object_=EntityRef(type="ProjectVersion", id=str(item.version_id)),
                )


# :::srv:::flow:::
# builds after registration
async def sync_content(settings: Settings) -> SyncResult:
    """Fetch the content repository, register its projects, then build the new ones.

    Functional: The registration is one transaction: a failure there changes nothing. Each
        build saves its own result, so a stop loses only the current build.
    Technical: Holds the file lock. No transaction is open during a build.
    Errors: SyncBusyError, ContentUnavailableError, ContentInvalidError, HostedModeError,
        IdentityMissingError, DatabaseUnavailableError, DockerUnavailableError,
        DockerFailedError, ProgramMissingError.
    """
    seed = identity_seed(settings)
    if seed is None:
        raise HostedModeError
    content = GitContent(settings)
    docker = docker_client(settings)
    with _sync_lock(settings.data_dir), log_context(LogContext()):
        sources = await content.projects()
        engine = create_database_engine(settings)
        try:
            factory = create_session_factory(engine)
            try:
                async with session_scope(factory) as session:
                    identity = await seed_identity(session, seed)
                    registered = await _register(session, identity, content, sources)
            except ProgrammingError as exc:
                raise IdentityMissingError from exc
            _log_registered(identity, registered)
            images = LocalBuild(docker, content)
            result = await build_projects(factory, docker, images, identity, registered)
        finally:
            await engine.dispose()
        with log_context(LogContext(org_id=str(identity.org_id), user_id=str(identity.user_id))):
            log_event(
                level="info",
                event="project.sync",
                msg="The sync is complete.",
                subject=SERVICE,
                predicate="syncs",
                object_=EntityRef(type="Repository", id=settings.content_url),
            )
    return result
