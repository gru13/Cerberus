"""Intent: Create the tables of projects.

Revision: 0002
Revises: 0001
"""

from collections.abc import Sequence

from cerberus.platform.db.sql_file import run_sql_file

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply this revision."""
    run_sql_file(__file__, "up")


def downgrade() -> None:
    """Undo this revision."""
    run_sql_file(__file__, "down")
