"""Every public table has the home the go-live plan gives it ("What happens to today's tables").

The AZM-184 backfill copies into these; a home that is missing fails here, not in the run.
Reads only. Needs a migrated Postgres (`DATABASE_URL`).
"""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# public table -> its home in the new schemas.
HOMES = {
    "activities": "audit.events",
    "deal_stage_events": "core.mandate_stage_history",
    "tool_runs": "intake.tool_runs",
    "command_runs": "audit.command_runs",
    "match_results": "intake.match_results",
    "match_scores": "intake.match_scores",
    "discovery_reviews": "intake.discovery_reviews",
    "linkedin_scans": "intake.linkedin_scans",
    "signals": "intake.signals",
    "feedback_submissions": "comms.feedback_submissions",
    "meetings": "comms.meetings",
    "notes": "core.notes",
    "interactions": "comms.email_messages",
    "mailbox_sync_cursors": "comms.sync_cursors",
    "attio_raw_events": "audit.raw_inputs",
    "attio_sync_state": "audit.attio_sync_state",
    "attio_sent_values": "audit.attio_sent_values",
    "auto_create_keys": "audit.auto_create_keys",
    "interaction_review_items": "comms.interaction_review_items",
    "benchmark_peer_cuts": "market.benchmark_peer_cuts",
    "benchmark_rules": "market.benchmark_rules",
    "organizations": "core.organizations",
    "person": "core.people",
    "deals": "core.mandates",
    "buyer_roles": "core.buyer_roles",
    "seller_roles": "core.seller_roles",
    "users": "core.users",
}


@pytest.mark.parametrize(("public_table", "home"), list(HOMES.items()))
async def test_each_public_table_has_its_planned_home(
    db_session: AsyncSession, public_table: str, home: str
) -> None:
    exists = await db_session.execute(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": home})
    assert exists.scalar_one(), f"{public_table} has no home: {home} is missing"


async def test_scribe_notes_have_a_column(db_session: AsyncSession) -> None:
    column = await db_session.execute(
        text(
            "SELECT count(*) FROM information_schema.columns "
            "WHERE table_schema = 'comms' AND table_name = 'meetings' "
            "AND column_name = 'user_notes'"
        )
    )
    assert column.scalar_one() == 1
