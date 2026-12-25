"""Intent: ${message}.

Revision: ${up_revision}
Revises: ${down_revision or "none"}
"""

from collections.abc import Sequence

from cerberus.platform.db.sql_file import run_sql_file

revision: str = ${repr(up_revision)}
down_revision: str | None = ${repr(down_revision)}
branch_labels: str | Sequence[str] | None = ${repr(branch_labels)}
depends_on: str | Sequence[str] | None = ${repr(depends_on)}


def upgrade() -> None:
    """Apply this revision."""
    run_sql_file(__file__, "up")


def downgrade() -> None:
    """Undo this revision."""
    run_sql_file(__file__, "down")
