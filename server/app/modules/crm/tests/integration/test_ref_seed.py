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
    "Advisory",
    "Sovereign Wealth Fund",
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
    "Accounting",
    "Arts & Crafts",
    "Beverages",
    "Electrical",
    "Gambling & Casinos",
    "Industrials & Manufacturing",
    "Insurance",
    "Investment",
    "Law Enforcement",
    "Medicine",
    "Non-Profit & Philanthropy",
    "Payments",
    "Political Organization",
    "Ranching",
    "Scientific & Academic Research",
    "Services",
    "Sports & Fitness",
    "Telecommunications",
    "Textiles",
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
    "general_supply", "lead", "qualified", "engaged", "mandate_signed", "preparation",
    "outreach", "non_binding_offers", "due_diligence", "closing", "closed",
)  # fmt: skip


def _sector_titles() -> tuple[str, ...]:
    return ORGANIZATION_FIELDS_BY_NAME["sector_focus"].options


def _hq_titles() -> tuple[str, ...]:
    return ORGANIZATION_FIELDS_BY_NAME["hq_country"].options


def _region_titles() -> tuple[str, ...]:
    return ORGANIZATION_FIELDS_BY_NAME["region"].options


async def test_eleven_stages_with_general_supply_first(db_session: AsyncSession) -> None:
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


# Live prod Attio list and person selects (each fully listed: under 20 options).
LIVE_SELECT_SETS = {
    "buyer_model": ("Model 1 (Network)", "Model 2 (Full Mandate)"),
    "buyer_mandate_status": ("Active", "Paused", "Completed", "Dormant"),
    "warmth": ("Cold", "Warm"),
    "outreach_tier": ("Archive", "Tier 1", "Tier 2", "Tier 3"),
    "appetite_signal": (
        "Expressed Interest Directly / Inbound Deal",
        "Listed on Business-for-Sale Platform",
        "No Signal",
        "Warm Introduction / Direct Outreach",
    ),
    "seller_relationship_status": (
        "Converted to Mandate",
        "No Response",
        "Not Contacted",
        "Not Now",
        "Outreach Sent",
        "Positive Response",
        "Referred Out",
    ),
    "attempt_channel": ("Email", "In Person", "Instagram DM", "LinkedIn InMail", "Phone"),
    "attempt_outcome": (
        "No Response",
        "Not Now",
        "Referred",
        "Responded Negatively",
        "Responded Positively",
    ),
    "contact_type": ("Angel", "Fund of Fund", "Investor"),
    "relationship_status": ("Warm", "Cold", "Closed"),
}
LIVE_PERSON_ROLES = (
    "Founder",
    "Investor (Junior)",
    "Investor (Senior)",
    "Operator",
    "Advisor",
    "Service Provider",
    "LP",
    "Other",
    "C-Suite",
)


@pytest.mark.parametrize(("set_code", "titles"), list(LIVE_SELECT_SETS.items()))
async def test_each_live_select_option_is_seeded(
    db_session: AsyncSession, set_code: str, titles: tuple[str, ...]
) -> None:
    rows = await db_session.execute(
        text("SELECT attio_option_title FROM ref.select_options WHERE set_code = :s"),
        {"s": set_code},
    )
    assert sorted(set(titles) - {r[0] for r in rows}) == []


async def test_each_live_person_role_maps_to_a_ref_code(db_session: AsyncSession) -> None:
    rows = await db_session.execute(
        text(
            "SELECT m.attio_option_title FROM ref.attio_option_map m "
            "JOIN ref.person_roles r ON r.code = m.ref_code "
            "WHERE m.attio_parent = 'person' AND m.attio_attribute = 'role'"
        )
    )
    assert sorted(set(LIVE_PERSON_ROLES) - {r[0] for r in rows}) == []


# The Engine's card moves (engine-frontend/app/components/mandates/materials.ts).
CARD_FLOWS = {
    "proposal": ("not_started", "drafted", "sent", "signed"),
    "client_nda": ("not_started", "drafted", "sent", "signed"),
    "engagement_contract": ("not_started", "drafted", "sent", "signed"),
    "financials": ("not_started", "drafted", "approved"),
    "teaser": ("not_started", "drafted", "approved"),
    "cim": ("not_started", "drafted", "approved"),
    "data_room": ("not_started", "live"),
    "deal_memo": ("not_started", "drafted", "approved"),
    "buyer_universe": ("not_started", "drafted", "approved"),
}


async def test_every_card_kind_is_seeded_with_its_status_flow(db_session: AsyncSession) -> None:
    rows = await db_session.execute(
        text(
            "SELECT k.code, s.status FROM ref.material_kinds k "
            "LEFT JOIN ref.material_kind_statuses s ON s.material_kind = k.code "
            "ORDER BY k.position, s.position"
        )
    )
    flows: dict[str, tuple[str, ...]] = {}
    for code, status in rows:
        flows[code] = (*flows.get(code, ()), status)
    assert flows == CARD_FLOWS
