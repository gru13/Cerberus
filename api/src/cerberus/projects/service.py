"""Intent: Read projects for the callers of this module."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cerberus.platform.identity.auth import Principal
from cerberus.projects.models import Project, ProjectVersion
from cerberus.projects.schemas import LatestVersion, ProjectConfig, ProjectList, ProjectSummary

# ==================== HELPERS ====================


def _summary(project: Project, version: ProjectVersion) -> ProjectSummary:
    """Make the list item of a project from its newest version.

    Functional: Without a valid config the title is the name.
    Technical: Converts the two rows to Pydantic models.
    """
    config = None if version.config is None else ProjectConfig.model_validate(version.config)
    return ProjectSummary(
        id=project.id,
        name=project.name,
        title=config.title if config else project.name,
        description=config.description if config else "",
        languages=config.languages if config else [],
        tags=config.tags if config else [],
        difficulty=config.difficulty if config else None,
        latest=LatestVersion.model_validate(version, from_attributes=True, extra="ignore"),
    )


# ==================== CORE ====================


# :::srv:::read:::
async def list_projects(session: AsyncSession, principal: Principal) -> ProjectList:
    """Return the projects of the organization, without the removed ones.

    Functional: Sorted by name, each with its newest version.
    Technical: One query; `DISTINCT ON` keeps the version with the highest number.
    """
    query = (
        select(Project, ProjectVersion)
        .join(ProjectVersion, ProjectVersion.project_id == Project.id)
        .where(
            Project.org_id == principal.org_id,
            ProjectVersion.org_id == principal.org_id,
            Project.removed.is_(False),
        )
        .distinct(Project.name)
        .order_by(Project.name, ProjectVersion.version_no.desc())
    )
    rows = await session.execute(query)
    return ProjectList(items=tuple(_summary(project, version) for project, version in rows))
