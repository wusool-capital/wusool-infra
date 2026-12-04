"""engine 0021: field history for core.users (2026-12-05)

core.users was left off the go-live plan's list of record tables that keep field-level
history, though names, emails, active flags and profile fields change. Its updates
already record an event (the mirror and PATCH /me), so the trigger only adds history.

Revision ID: e7b2c4d9a613
Revises: d5a8e1c3f927
Create Date: 2026-12-05 00:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e7b2c4d9a613"
down_revision: str | Sequence[str] | None = "d5a8e1c3f927"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("SET ROLE wusool_owner")
    op.execute(
        "CREATE TRIGGER trg_users_changes AFTER UPDATE ON core.users "
        "FOR EACH ROW EXECUTE FUNCTION audit.capture_changes()"
    )
    op.execute("RESET ROLE")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("SET ROLE wusool_owner")
    op.execute("DROP TRIGGER trg_users_changes ON core.users")
    op.execute("RESET ROLE")
