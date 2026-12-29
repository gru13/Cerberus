"""Intent: Keep the versions of one project.

Why: A version never changes its content, so this is apart from the sync flow.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cerberus.platform.interfaces import ProjectSource
from cerberus.projects.checks import CheckedProject
from cerberus.projects.content import GitContent
from cerberus.projects.image_tests import TestRun
from cerberus.projects.models import Project, ProjectVersion
from cerberus.projects.schemas import SyncedProject, SyncStatus

# ==================== HELPERS ====================


async def _add_version(
    session: AsyncSession,
    project: Project,
    newest: ProjectVersion | None,
    source: ProjectSource,
    checked: CheckedProject,
) -> ProjectVersion:
    """Make the version of this commit the newest version of the project.

    Functional: A version never changes its content.
    Technical: A commit that has a version gets the next number, without a new row.
    Why: The main branch can go back to an old commit, and a commit has one version.
    """
    version_no = newest.version_no + 1 if newest else 1
    version = await session.scalar(
        select(ProjectVersion).where(
            ProjectVersion.org_id == project.org_id,
            ProjectVersion.project_id == project.id,
            ProjectVersion.commit_sha == source.commit.commit_sha,
        )
    )
    if version is None:
        version = ProjectVersion(
            org_id=project.org_id,
            user_id=project.user_id,
            project_id=project.id,
            repo_url=source.commit.repository,
            repo_path=source.repo_path,
            commit_sha=source.commit.commit_sha,
            config=checked.config,
            tasks=checked.tasks,
            status="broken" if checked.failure else "registered",
            failure=checked.failure,
        )
        session.add(version)
    version.version_no = version_no
    await session.flush()
    return version


# ==================== CORE ====================


# :::srv:::read:::
async def newest_version(session: AsyncSession, project: Project) -> ProjectVersion | None:
    """Return the version of the project with the highest number.

    Functional: None when the project has no version.
    Technical: One query that filters on the organization.
    """
    query = (
        select(ProjectVersion)
        .where(ProjectVersion.org_id == project.org_id, ProjectVersion.project_id == project.id)
        .order_by(ProjectVersion.version_no.desc())
        .limit(1)
    )
    return await session.scalar(query)


# :::srv:::read:::
async def get_version(
    session: AsyncSession, org_id: uuid.UUID, version_id: uuid.UUID
) -> ProjectVersion:
    """Return one version of the organization.

    Functional: The caller knows that the version exists.
    Technical: One query that filters on the organization.
    """
    query = select(ProjectVersion).where(
        ProjectVersion.org_id == org_id, ProjectVersion.id == version_id
    )
    return (await session.scalars(query)).one()


# :::srv:::write:::
async def save_build(
    session: AsyncSession,
    org_id: uuid.UUID,
    version_id: uuid.UUID,
    run: TestRun,
    image_id: str | None,
) -> None:
    """Save the result of the build and the test run of one version.

    Functional: A run that passes gives `available`. Else the version is `broken`, and the
        image columns are empty.
    Technical: The caller owns the transaction.
    """
    version = await get_version(session, org_id, version_id)
    passed = run.failure is None
    version.status = "available" if passed else "broken"
    version.failure = run.failure
    version.image_id = image_id if passed else None
    version.test_count = run.test_count if passed else None
    version.test_runtime_s = run.runtime_s if passed else None
    version.built_at = datetime.now(UTC) if passed else None


# :::srv:::write:::
async def sync_project(
    session: AsyncSession,
    content: GitContent,
    project: Project,
    source: ProjectSource,
    checked: CheckedProject,
) -> SyncedProject:
    """Add a version when the folder of a project changed.

    Functional: `broken` also names a project that stays broken.
    Technical: Compares the git id of the folder at the old and the new commit. A missing
        old commit counts as a change.
    Errors: ContentInvalidError.
    """
    newest = await newest_version(session, project)
    returned = project.removed
    project.removed = False
    same = newest is not None and await content.tree_id(
        newest.commit_sha, newest.repo_path
    ) == await content.tree_id(source.commit.commit_sha, source.repo_path)
    status: SyncStatus = "unchanged" if same else "changed"
    if newest is None or returned:
        status = "added"
    if newest is None or not same:
        newest = await _add_version(session, project, newest, source, checked)
    if newest.status == "broken":
        status = "broken"
    return SyncedProject(
        name=project.name,
        status=status,
        project_id=project.id,
        version_id=newest.id,
        failure=newest.failure,
    )
