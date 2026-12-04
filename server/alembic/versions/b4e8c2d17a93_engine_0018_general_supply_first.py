"""engine 0018: General Supply first in the stage order (2026-12-04)

The Engine treats stage order as progress: a deal at or after Mandate signed is a
mandate, and the stage bar fills up to the current stage. General Supply is an early
opportunity bucket, not a step past Closed, so it moves from position 11 to 1 and the
ten plan stages shift down one. This matches engine-frontend/app/lib/stages.ts.

`position` is UNIQUE and limited to 1..11, so the CHECK is dropped while the rows
move through a free range, then restored.

Revision ID: b4e8c2d17a93
Revises: a7d31e9c5f04
Create Date: 2026-12-04 00:00:00.000000

"""

from collections.abc import Sequence

from sqlalchemy.util import await_only

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b4e8c2d17a93"
down_revision: str | Sequence[str] | None = "a7d31e9c5f04"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _run_script(sql: str) -> None:
    """Run a multi-statement script inside Alembic's transaction.

    asyncpg prepares single statements, so a script goes through its simple
    query protocol on the same connection. The SELECT opens the transaction
    first, so the script cannot run outside it.
    """
    op.execute("SELECT 1")
    driver = op.get_bind().connection.driver_connection
    if driver is None:
        raise RuntimeError("no database connection")
    await_only(driver.execute(sql))


UPGRADE_SQL = r"""
SET ROLE wusool_owner;
ALTER TABLE ref.mandate_stages DROP CONSTRAINT mandate_stages_position_check;
UPDATE ref.mandate_stages SET position = position + 100;
UPDATE ref.mandate_stages
   SET position = CASE WHEN code = 'general_supply' THEN 1 ELSE position - 99 END;
ALTER TABLE ref.mandate_stages
  ADD CONSTRAINT mandate_stages_position_check CHECK (position BETWEEN 1 AND 11);
RESET ROLE;
"""

DOWNGRADE_SQL = r"""
SET ROLE wusool_owner;
ALTER TABLE ref.mandate_stages DROP CONSTRAINT mandate_stages_position_check;
UPDATE ref.mandate_stages SET position = position + 100;
UPDATE ref.mandate_stages
   SET position = CASE WHEN code = 'general_supply' THEN 11 ELSE position - 101 END;
ALTER TABLE ref.mandate_stages
  ADD CONSTRAINT mandate_stages_position_check CHECK (position BETWEEN 1 AND 11);
RESET ROLE;
"""


def upgrade() -> None:
    """Upgrade schema."""
    _run_script(UPGRADE_SQL)


def downgrade() -> None:
    """Downgrade schema."""
    _run_script(DOWNGRADE_SQL)
