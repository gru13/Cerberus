"""Intent: Serve the project routes."""

from fastapi import APIRouter

from cerberus.platform.db import SessionDep
from cerberus.platform.identity.access import PrincipalDep
from cerberus.projects.schemas import ProjectList
from cerberus.projects.service import list_projects

router = APIRouter()


# :::rt:::
@router.get("/projects", operation_id="list_projects")
async def get_projects(session: SessionDep, principal: PrincipalDep) -> ProjectList:
    """List the projects of the content repository."""
    return await list_projects(session, principal)
