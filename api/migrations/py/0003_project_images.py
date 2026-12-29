"""Intent: Add the image and test columns of a project version.

Revision: 0003
Revises: 0002
"""

from collections.abc import Sequence

from cerberus.platform.db.sql_file import run_sql_file

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply this revision."""
    run_sql_file(__file__, "up")


def downgrade() -> None:
    """Undo this revision."""
    run_sql_file(__file__, "down")
