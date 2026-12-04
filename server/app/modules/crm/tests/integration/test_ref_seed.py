"""The `ref` seed (engine 0017) resolves every Attio title the dual write sends.

Reads only: the seed is committed by migration, so nothing here writes. Needs a
reachable disposable Postgres (`DATABASE_URL`); skips otherwise.
"""

from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.crm.persistence.core_links import (
    BUYER_ROLE_GEOGRAPHIES,
    BUYER_TARGET_SECTOR,
    ORGANIZATION_CATEGORIES,
    ORGANIZATION_GEOGRAPHIC_FOCUS,
    ORGANIZATION_SECTOR_FOCUS,
    ORGANIZATION_STAGE_FOCUS,
    ORGANIZATION_TYPE,
    SELLER_ROLE_SECTORS,
    CodeSource,
    resolve_codes,
)
from app.modules.ddl_commands.api.organizations import ORGANIZATION_FIELDS_BY_NAME

# Live prod Attio, Deal_V2 `deal_stage`, read 2026-12-04.
LIVE_DEAL_STAGE_TITLES = {
    "Lead": "lead",
    "Qualified": "qualified",
    "Engaged": "engaged",
    "Mandate signed": "mandate_signed",
    "Preparation": "preparation",
    "Outreach": "outreach",
    "Non-binding offers": "non_binding_offers",
    "Due diligence": "due_diligence",
    "Closing": "closing",
    "Closed": "closed",
    "General Supply": "general_supply",
}
# Titles still on archived `deals` records or on older Deal_V2 stages.
LEGACY_DEAL_STAGE_TITLES = {
    "Teaser In Progress": "preparation",
    "Due Diligence": "due_diligence",
    "Exclusivity": "due_diligence",
}
# Live prod Attio `companies` and `organizations` selects (the MCP lists 20 options each).
LIVE_ORGANIZATION_TYPES = (
    "Startup", "Family Office", "Angel Syndicate", "Client: Advisory", "Private Credit",
    "Secondaries", "Event", "Private Equity", "Venture Builder", "Venture Capital",
    "Venture Debt", "Asset Management", "Real Estate", "M&A Advisory", "Growth Equity",
    "Target", "Corporation", "HNWI", "Roll-up", "Government Entity",
    "Crowdfunding",
    "Investment Bank",
    "Service Provider",
    "Client: Buy-Side",
    "Corporate",
    "Accelerator/Incubator",
    "Association",
    "Multi-Family Office",
    "Roll",
)  # fmt: skip
LIVE_STAGE_FOCUS = (
    "Ideation", "Pre-Seed", "Seed", "Series A", "Series B", "Series C", "Acquisition",
    "MVP", "Growth", "Other", "Angel", "Mid-Cap", "Small-Cap", "Large-Cap", "Series D+",
    "Late Stage", "Pre-Sale", "Early Exploration", "Active Mandate", "Post-Completion",
    "Pre-IPO",
)  # fmt: skip
LIVE_CATEGORIES = (
    "Agriculture", "Arts", "Communications", "Consumer Electronics", "E-Learning", "Energy",
    "Events", "Finance", "Ground Transportation", "Higher Education", "Investment Banking",
    "Mobile", "Oil & Gas", "Paper Goods", "Printing", "Publishing", "Restaurants", "Tobacco",
    "Transportation", "Travel & Leisure",
)  # fmt: skip
LIVE_GEOGRAPHIC_FOCUS = (
    "Nigeria", "SEA", "LATAM", "South Africa", "Emerging Markets", "Egypt", "Qatar", "Kenya",
    "Kazakhstan", "Asia", "MENA", "UAE", "Bahrain", "Global", "USA", "Morocco", "Africa",
    "Pakistan", "Europe", "Jordan",
    "KSA",
)  # fmt: skip
BUYER_TARGET_REGIONS = (
    "GCC", "MENA", "MENATP", "Africa", "Asia", "Europe", "Southeast Asia", "Latin America",
    "Emerging Markets", "Global",
)  # fmt: skip

STAGE_CODES_IN_ORDER = (
    "lead", "qualified", "engaged", "mandate_signed", "preparation", "outreach",
    "non_binding_offers", "due_diligence", "closing", "closed", "general_supply",
)  # fmt: skip


def _sector_titles() -> tuple[str, ...]:
    return ORGANIZATION_FIELDS_BY_NAME["sector_focus"].options


def _hq_titles() -> tuple[str, ...]:
    return ORGANIZATION_FIELDS_BY_NAME["hq_country"].options


def _region_titles() -> tuple[str, ...]:
    return ORGANIZATION_FIELDS_BY_NAME["region"].options


async def test_eleven_stages_with_general_supply_last(db_session: AsyncSession) -> None:
    codes = (
        await db_session.execute(text("SELECT code FROM ref.mandate_stages ORDER BY position"))
    ).scalars().all()  # fmt: skip
    assert tuple(codes) == STAGE_CODES_IN_ORDER


@pytest.mark.parametrize(
    ("title", "stage_code"),
    [*LIVE_DEAL_STAGE_TITLES.items(), *LEGACY_DEAL_STAGE_TITLES.items()],
)
async def test_stage_map_resolves_each_deal_title(
    db_session: AsyncSession, title: str, stage_code: str
) -> None:
    # The same join the mirror uses (`_STAGE_CODE` in core_mirror.py).
    resolved = (
        await db_session.execute(
            text(
                "SELECT m.stage_code FROM ref.attio_stage_map m "
                "JOIN ref.mandate_stages s ON s.code = m.stage_code "
                "WHERE m.attio_stage_title = :title AND m.stage_code IS NOT NULL LIMIT 1"
            ),
            {"title": title},
        )
    ).scalar_one_or_none()
    assert resolved == stage_code


@pytest.mark.parametrize(
    ("source", "titles"),
    [
        pytest.param(ORGANIZATION_SECTOR_FOCUS.source, _sector_titles(), id="sector_focus"),
        pytest.param(BUYER_TARGET_SECTOR, _sector_titles(), id="target_vertical"),
        pytest.param(SELLER_ROLE_SECTORS.source, _sector_titles(), id="seller_sector"),
        pytest.param(ORGANIZATION_TYPE.source, LIVE_ORGANIZATION_TYPES, id="type"),
        pytest.param(ORGANIZATION_STAGE_FOCUS.source, LIVE_STAGE_FOCUS, id="stage_focus"),
        pytest.param(ORGANIZATION_CATEGORIES.source, LIVE_CATEGORIES, id="categories"),
        pytest.param(
            ORGANIZATION_GEOGRAPHIC_FOCUS.source,
            LIVE_GEOGRAPHIC_FOCUS + _hq_titles() + _region_titles(),
            id="geographic_focus",
        ),
        pytest.param(BUYER_ROLE_GEOGRAPHIES.source, BUYER_TARGET_REGIONS, id="target_region"),
        pytest.param(
            BUYER_ROLE_GEOGRAPHIES.source,
            ORGANIZATION_FIELDS_BY_NAME["hq_country"].options,
            id="target_country",
        ),
    ],
)
async def test_attio_vocabulary_resolves_through_core_links(
    db_session: AsyncSession, source: CodeSource, titles: tuple[str, ...]
) -> None:
    codes = await resolve_codes(db_session, source, list(titles))
    unresolved = sorted(title for title, code in codes.items() if code is None)
    assert unresolved == []


async def test_aed_is_pegged_at_the_plan_rate(db_session: AsyncSession) -> None:
    rate = (
        await db_session.execute(
            text(
                "SELECT usd_per_unit FROM ref.fx_rates "
                "WHERE currency = 'AED' AND valid_from = '2000-01-01'"
            )
        )
    ).scalar_one()
    assert rate == Decimal("0.27229408")
