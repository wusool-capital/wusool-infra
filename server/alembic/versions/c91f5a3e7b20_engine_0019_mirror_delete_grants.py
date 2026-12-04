"""engine 0019: DELETE grants for the tables the dual write replaces (2026-12-04)

wusool_app gets DELETE only per table (engine 0001). The core mirror replaces a
record's domains, emails and link rows by deleting the ones Attio no longer
holds, and none of these tables had the grant, so the first prod dual write
failed with InsufficientPrivilegeError.

Revision ID: c91f5a3e7b20
Revises: b4e8c2d17a93
Create Date: 2026-12-04 00:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c91f5a3e7b20"
down_revision: str | Sequence[str] | None = "b4e8c2d17a93"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Kept in step with crm/persistence/core_mirror.py and core_links.py by
# crm/tests/integration/test_core_mirror_app_role.py.
TABLES = (
    "core.organization_domains",
    "core.person_emails",
    "core.organization_types",
    "core.organization_sector_focus",
    "core.organization_stage_focus",
    "core.organization_geographic_focus",
    "core.organization_categories",
    "core.buyer_role_geographies",
    "core.seller_role_sectors",
    "core.person_roles",
)


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("SET ROLE wusool_owner")
    op.execute(f"GRANT DELETE ON {', '.join(TABLES)} TO wusool_app")
    op.execute("RESET ROLE")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("SET ROLE wusool_owner")
    op.execute(f"REVOKE DELETE ON {', '.join(TABLES)} FROM wusool_app")
    op.execute("RESET ROLE")
