"""Return shapes of `attio_sync.py`'s `_organization_params`/`_person_params`/
`_deal_params`/`_buyer_role_params`/`_seller_role_params`/`_note_params` row
builders — one `TypedDict` per table, matching each field's actual
constructed type (the `attio.providers.attio.values` extraction helper it comes
from — `first`/`ref`/`actor` -> `str | None`, `titles` -> `list[str]`,
`boolean` -> `bool | None`, `number` -> `float | None`, `money` ->
`MoneyJson | None`, etc.), not necessarily the eventual Postgres column type
after SQLAlchemy/asyncpg coercion.

The `_*_batch_params` wrappers (`full_resync.py`'s batch path) mutate/
reshape a couple of these dicts field-by-field (`_deal_batch_params` even
pops `buyer_id`/`seller_id` for two different replacement keys) — genuinely
structural changes a `TypedDict` can't express as a mutation-in-place, so
those four stay `-> dict`, untyped.

The raw Attio API input these builders parse (`data: AttioRecord`) is a
`TypedDict` for its container shape only — which leaf fields are actually
populated is genuinely attribute-type-dependent, already safely resolved
field-by-field via `attio.providers.attio.values`.
"""

from datetime import date, datetime, timedelta
from typing import TypedDict

from app.modules.attio.domain.records import AttioRecord
from app.modules.attio.providers.attio.money import MoneyJson


class OrganizationParams(TypedDict):
    attio_id: str
    name: str
    description: str | None
    type: list[str]
    client_type: str | None
    sector_focus: list[str]
    stage_focus: list[str]
    geographic_focus: list[str]
    hq_country: str | None
    region: str | None
    domains: list[str]
    categories: list[str]
    relationship_status: str | None
    connection_strength: str | None
    owner_attio_id: str | None
    last_interaction_at: datetime | None
    first_interaction_at: datetime | None
    next_interaction_at: datetime | None
    first_email_interaction_at: datetime | None
    last_email_interaction_at: datetime | None
    first_calendar_interaction_at: datetime | None
    last_calendar_interaction_at: datetime | None
    next_calendar_interaction_at: datetime | None
    last_interaction_channel: str | None
    last_interaction_subject: str | None
    last_interaction_owner: str | None
    strongest_connection_user: str | None
    funding_raised: MoneyJson | None
    estimated_arr: str | None
    raw_attio: AttioRecord
    angellist: str | None
    facebook: str | None
    instagram: str | None
    twitter: str | None
    twitter_follower_count: int | None
    foundation_date: date | None
    ticket_size: str | None
    lead_source: str | None
    lead_source_detail: str | None
    is_active: bool | None
    employee_range: str | None
    linkedin: str | None
    logo_url: str | None
    source_place_id: str | None


class PersonParams(TypedDict):
    attio_id: str
    name: str
    role: str | None
    company_attio_id: str | None
    email: list[str]
    linkedin: str | None
    relationship_status: str | None
    connection_strength: str | None
    owner_attio_id: str | None
    last_interaction_at: datetime | None
    first_interaction_at: datetime | None
    next_interaction_at: datetime | None
    first_email_interaction_at: datetime | None
    last_email_interaction_at: datetime | None
    first_calendar_interaction_at: datetime | None
    last_calendar_interaction_at: datetime | None
    next_calendar_interaction_at: datetime | None
    last_interaction_channel: str | None
    last_interaction_subject: str | None
    last_interaction_owner: str | None
    strongest_connection_user: str | None
    lead_source: str | None
    lead_source_detail: str | None
    job_title: str | None
    contact_type: str | None
    phone: str | None
    avatar_url: str | None
    angellist: str | None
    facebook: str | None
    instagram: str | None
    twitter: str | None
    twitter_follower_count: int | None
    raw_attio: AttioRecord


class DealParams(TypedDict):
    attio_id: str
    name: str
    stage: str | None
    stage_changed_at: datetime | None
    deal_status: str | None
    last_interaction_at: datetime | None
    next_interaction_at: datetime | None
    last_interaction_subject: str | None
    last_interaction_owner: str | None
    connection_strength: str | None
    time_in_stage: timedelta | None
    buyer_id: str | None
    seller_id: str | None
    owner_attio_id: str | None
    value: MoneyJson | None
    teaser_status: str | None
    nda_count: int
    cim_ready: bool | None
    deal_memo_ready: bool | None
    contract_signed_date: date | None
    exclusivity_date: date | None
    data_room_substatus: str | None
    nda_status: str | None
    estimated_deal_value_usd: float | None
    expected_close_date: date | None
    fee: float | None
    assigned_advisor: list[str]
    deal_type: str | None
    universe_constructed: bool
    universe_size: int | None
    shortlist_approved: bool
    shortlist_size: int | None
    tier1_contacted: int | None
    responses: int | None
    counterparty_interested: int | None
    mandate_start_date: date | None
    mandate_expiry_date: date | None
    retainer_amount: MoneyJson | None
    source_mandate_entry_id: str | None
    raw_attio: AttioRecord


class BuyerRoleParams(TypedDict):
    org_attio_id: str
    model: str | None
    mandate_status: str | None
    ebitda_floor: MoneyJson | None
    check_size_min: MoneyJson | None
    check_size_max: MoneyJson | None
    ev_ceiling: MoneyJson | None
    deal_structure_tolerance: str | None
    earnout_tolerance: bool | None
    profitable_only: bool | None
    investment_strategy: str | None
    notes: str | None
    key_contact_attio_id: str | None
    acquisition_enrichment: str | None
    deals_introduced: int | None
    deals_converted: int | None
    ebitda_ceiling: MoneyJson | None
    estimated_aum: MoneyJson | None
    notable_investments: str | None
    key_personnel: str | None
    relationship_warmth: str | None
    target_region: list[str]
    target_country: list[str]
    last_mandate_briefing_date: date | None
    prior_gcc_acquisition: str | None
    # The row's grain, plus two carry-overs of the same-named Organization values.
    target_vertical: str | None
    target_stage: str | None
    ticket_size: str | None
    is_active: bool
    legacy_entry_id: str
    raw_attio: AttioRecord


class SellerRoleParams(TypedDict):
    org_attio_id: str
    # Attio multiselect, mirroring `Organization.sector_focus` in shape and vocabulary.
    sector: list[str]
    outreach_tier: str | None
    appetite_signal: str | None
    relationship_status: str | None
    est_revenue: MoneyJson | None
    est_ebitda: MoneyJson | None
    owner_salary: MoneyJson | None
    valuation_low: MoneyJson | None
    valuation_mid: MoneyJson | None
    valuation_high: MoneyJson | None
    sell_timeline: str | None
    readiness_score: float | None
    readiness_band: str | None
    last_attempt_date: date | None
    last_attempt_channel: str | None
    last_attempt_outcome: str | None
    lead_quality_score: float | None
    re_engage_date: date | None
    is_active: bool
    years_active: int | None
    funding_stage: str | None
    revenue_last_full_year: MoneyJson | None
    revenue_year_before: MoneyJson | None
    gross_margin_pct: float | None
    ebitda_deducts_salary: bool | None
    annual_rent_cost: MoneyJson | None
    largest_customer_revenue_pct: float | None
    repeat_revenue_pct: float | None
    location_count: int | None
    # Lead-magnet tool output (2026-09-06)
    benchmark_score: float | None
    benchmark_band: str | None
    benchmark_quartile: str | None
    pct_ebitda_margin: float | None
    pct_revenue_growth: float | None
    pct_revenue_per_employee: float | None
    pct_concentration: float | None
    pct_gross_margin: float | None
    pct_premises_cost: float | None
    pct_recurring_revenue: float | None
    pct_capital_efficiency: float | None
    pct_revenue_scale: float | None
    implied_ev_low: MoneyJson | None
    implied_ev_high: MoneyJson | None
    ebitda_adjusted: MoneyJson | None
    headcount: int | None
    days_to_get_paid: int | None
    data_consent: bool | None
    lead_priority: str | None
    routing_reason: str | None
    quality_check: str | None
    benchmark_review: str | None
    include_in_benchmark: bool | None
    review_note: str | None
    headline_flag: str | None
    recommended_referral: str | None
    legacy_entry_id: str
    raw_attio: AttioRecord


class NoteParams(TypedDict):
    id: str
    attio_id: str
    organization_id: str | None
    person_id: str | None
    buyer_role_entry_id: str | None
    seller_role_entry_id: str | None
    note_type: str | None
    primary_role: str | None
    content: str | None
    created_at: datetime | None
    raw_attio: AttioRecord
