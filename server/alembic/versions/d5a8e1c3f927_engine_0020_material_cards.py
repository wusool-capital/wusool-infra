"""engine 0020: Deal memo and Buyer universe cards, and every card's statuses (2026-12-05)

Attio deals track deal_memo_ready and universe_constructed, which no material card
held, so the AZM-184 backfill had nowhere to put them. Two document cards take them.

ref.material_kind_statuses was never seeded, so no docs.materials row could exist:
its status, even the default not_started, needs a row here. The statuses follow the
Engine's card moves (engine-frontend/app/components/mandates/materials.ts).

Revision ID: d5a8e1c3f927
Revises: c91f5a3e7b20
Create Date: 2026-12-05 00:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d5a8e1c3f927"
down_revision: str | Sequence[str] | None = "c91f5a3e7b20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_KINDS = (
    ("deal_memo", "Deal memo", 8),
    ("buyer_universe", "Buyer universe", 9),
)

AGREEMENT_STATUSES = ("not_started", "drafted", "sent", "signed")
DOCUMENT_STATUSES = ("not_started", "drafted", "approved")
DATA_ROOM_STATUSES = ("not_started", "live")

STATUSES_BY_KIND = {
    "proposal": AGREEMENT_STATUSES,
    "client_nda": AGREEMENT_STATUSES,
    "engagement_contract": AGREEMENT_STATUSES,
    "financials": DOCUMENT_STATUSES,
    "teaser": DOCUMENT_STATUSES,
    "cim": DOCUMENT_STATUSES,
    "data_room": DATA_ROOM_STATUSES,
    "deal_memo": DOCUMENT_STATUSES,
    "buyer_universe": DOCUMENT_STATUSES,
}


def _status_rows() -> str:
    return ",\n  ".join(
        f"('{kind}', '{status}', {position})"
        for kind, statuses in STATUSES_BY_KIND.items()
        for position, status in enumerate(statuses, start=1)
    )


def upgrade() -> None:
    """Upgrade schema."""
    kinds = ",\n  ".join(
        f"('{code}', '{label}', {position}, 'document', 'sell')"
        for code, label, position in NEW_KINDS
    )
    op.execute("SET ROLE wusool_owner")
    op.execute(
        "INSERT INTO ref.material_kinds (code, label, position, kind, sides) VALUES\n  "
        f"{kinds}\nON CONFLICT DO NOTHING"
    )
    op.execute(
        "INSERT INTO ref.material_kind_statuses (material_kind, status, position) VALUES\n  "
        f"{_status_rows()}\nON CONFLICT DO NOTHING"
    )
    op.execute("RESET ROLE")


def downgrade() -> None:
    """Downgrade schema."""
    pairs = ", ".join(
        f"('{kind}', '{status}')"
        for kind, statuses in STATUSES_BY_KIND.items()
        for status in statuses
    )
    codes = ", ".join(f"'{code}'" for code, _, _ in NEW_KINDS)
    op.execute("SET ROLE wusool_owner")
    op.execute(f"DELETE FROM ref.material_kind_statuses WHERE (material_kind, status) IN ({pairs})")
    op.execute(f"DELETE FROM ref.material_kinds WHERE code IN ({codes})")
    op.execute("RESET ROLE")
