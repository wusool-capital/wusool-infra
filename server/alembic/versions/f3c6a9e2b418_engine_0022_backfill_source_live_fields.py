"""engine 0022: a 'backfill' raw-input source and three live fields in core (2026-12-05)

The AZM-184 backfill keeps each migrated record's payload in audit.raw_inputs, and the
source CHECK had no value for it; external_id carries the kind (attio:, scribe:, ...).

connection_strength_score (written by the interactions engine) and a buyer role's
deals_introduced and deals_converted (Attio fields) had no core column, so every
public column now has a home, as the backfill plan requires.

Revision ID: f3c6a9e2b418
Revises: e7b2c4d9a613
Create Date: 2026-12-05 00:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f3c6a9e2b418"
down_revision: str | Sequence[str] | None = "e7b2c4d9a613"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SOURCES = (
    "attio_webhook",
    "vantagekit_webhook",
    "sanity_webhook",
    "gmail_push",
    "gmail_poll",
    "calendar_push",
    "calendar_poll",
    "lead_magnet",
    "upload",
    "claude_import",
    "apollo",
    "scribe",
    "bedrock",
    "google_places",
    "firecrawl",
)


def _source_check(sources: Sequence[str], *, not_valid: bool = False) -> str:
    allowed = ", ".join(f"'{s}'" for s in sources)
    return (
        "ALTER TABLE audit.raw_inputs ADD CONSTRAINT raw_inputs_source_check "
        f"CHECK (source IN ({allowed})){' NOT VALID' if not_valid else ''}"
    )


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("SET ROLE wusool_owner")
    op.execute("ALTER TABLE audit.raw_inputs DROP CONSTRAINT raw_inputs_source_check")
    op.execute(_source_check((*SOURCES, "backfill")))
    op.execute(
        "ALTER TABLE core.organization_interaction_stats ADD COLUMN connection_strength_score numeric"
    )
    op.execute(
        "ALTER TABLE core.person_interaction_stats ADD COLUMN connection_strength_score numeric"
    )
    op.execute(
        "ALTER TABLE core.buyer_roles "
        "ADD COLUMN deals_introduced integer CHECK (deals_introduced >= 0), "
        "ADD COLUMN deals_converted integer CHECK (deals_converted >= 0)"
    )
    op.execute("RESET ROLE")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("SET ROLE wusool_owner")
    op.execute(
        "ALTER TABLE core.buyer_roles DROP COLUMN deals_introduced, DROP COLUMN deals_converted"
    )
    op.execute("ALTER TABLE core.person_interaction_stats DROP COLUMN connection_strength_score")
    op.execute(
        "ALTER TABLE core.organization_interaction_stats DROP COLUMN connection_strength_score"
    )
    # raw_inputs is append-only, so backfill rows stay; NOT VALID spares them the old check.
    op.execute("ALTER TABLE audit.raw_inputs DROP CONSTRAINT raw_inputs_source_check")
    op.execute(_source_check(SOURCES, not_valid=True))
    op.execute("RESET ROLE")
