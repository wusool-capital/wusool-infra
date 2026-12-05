"""The valuation tool's file seeds the market tables (engine 0023), as the go-live plan counts.

Reads only: the seed is committed by migration. Needs a migrated Postgres (`DATABASE_URL`).
"""

from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.parametrize(
    ("table", "rows"),
    [
        ("market.comps", 983),
        ("market.vc_rounds", 126),
        ("market.listed_comps", 268),
        ("market.valuation_rules", 123),
        ("ref.valuation_groups", 33),
    ],
)
async def test_each_dataset_loads_the_planned_rows(
    db_session: AsyncSession, table: str, rows: int
) -> None:
    count = await db_session.execute(text(f"SELECT count(*) FROM {table}"))  # noqa: S608
    assert count.scalar_one() == rows


async def test_every_seeded_row_is_verified_and_cites_the_file(db_session: AsyncSession) -> None:
    unproven = await db_session.execute(
        text(
            "SELECT count(*) FROM market.comps c JOIN audit.evidence e ON e.id = c.evidence_id "
            "JOIN audit.raw_inputs r ON r.id = e.raw_input_id "
            "WHERE NOT c.is_verified OR e.locator NOT LIKE '$.transactions[%' "
            "OR r.external_id NOT LIKE 'valuation.json:%'"
        )
    )
    assert unproven.scalar_one() == 0


async def test_a_transaction_keeps_its_figures_in_whole_usd(db_session: AsyncSession) -> None:
    row = (
        await db_session.execute(
            text(
                "SELECT sector_code, country_code, enterprise_value_usd, ev_revenue, ev_ebitda "
                "FROM market.comps WHERE target_name = 'Independent Reserve'"
            )
        )
    ).one()
    assert tuple(row) == (
        "blockchain_crypto",
        "AU",
        Decimal("117000000"),
        Decimal("5"),
        Decimal("18.2"),
    )


async def test_the_planned_rows_are_left_out(db_session: AsyncSession) -> None:
    # Left out: 15 with no known sector, one with no multiple, a repeat, and Gozem (HQ "Africa").
    present = await db_session.execute(
        text(
            "SELECT count(*) FROM market.comps WHERE target_name IN "
            "('Professional Testing Laboratory LLC', 'Finlandia Vodka', 'Jackpocket')"
        )
    )
    kaleyra = await db_session.execute(
        text("SELECT count(*) FROM market.comps WHERE target_name = 'Kaleyra'")
    )
    gozem = await db_session.execute(
        text("SELECT count(*) FROM market.vc_rounds WHERE company_name = 'Gozem'")
    )
    assert (present.scalar_one(), kaleyra.scalar_one(), gozem.scalar_one()) == (0, 1, 0)


async def test_the_attio_sectors_keep_their_codes(db_session: AsyncSession) -> None:
    # A label both lists share stays the Attio row, so the option map still resolves.
    code = await db_session.execute(
        text("SELECT code FROM ref.sectors WHERE label = 'Asset Management'")
    )
    assert code.scalar_one() == "asset_management"


@pytest.mark.parametrize("table", ["benchmark_peer_cuts", "benchmark_rules"])
async def test_the_benchmark_data_is_copied_whole(db_session: AsyncSession, table: str) -> None:
    # Engine 0024: every public row moves, keeping its id and its editor's Slack id.
    missing = await db_session.execute(
        text(
            f"SELECT count(*) FROM public.{table} p LEFT JOIN market.{table} m "  # noqa: S608
            "ON m.id = p.id AND m.updated_by_slack_id = p.updated_by WHERE m.id IS NULL"
        )
    )
    assert missing.scalar_one() == 0
