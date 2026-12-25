"""Intent: Expose the database parts that other modules use (story 8.2.1)."""

from cerberus.platform.db.base import Base, TenantMixin
from cerberus.platform.db.engine import create_database_engine, create_session_factory
from cerberus.platform.db.errors import DatabaseUnavailableError
from cerberus.platform.db.session import SessionDep, session_scope

__all__ = [
    "Base",
    "DatabaseUnavailableError",
    "SessionDep",
    "TenantMixin",
    "create_database_engine",
    "create_session_factory",
    "session_scope",
]
