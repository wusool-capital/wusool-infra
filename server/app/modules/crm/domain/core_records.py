"""Core-schema records the dual-write mirror keeps beside the public tables.

Each record is keyed on its Attio id so the mirror finds the core row without
knowing its uuid. Parents are referenced by Attio id too, and the mirror
resolves them. Money is USD only: Attio amounts are USD, and core has no currency.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from app.modules.events import ActorKind, EventSource


class MirrorEntity(StrEnum):
    USER = "user"
    ORGANIZATION = "organization"
    PERSON = "person"
    BUYER_ROLE = "buyer_role"
    SELLER_ROLE = "seller_role"
    MANDATE = "mandate"
    COUNTERPARTY = "counterparty"
    NOTE = "note"
    MEETING = "meeting"


class MirrorOutcome(StrEnum):
    WRITTEN = "written"
    UNCHANGED = "unchanged"
    SKIPPED = "skipped"


class SkipCode(StrEnum):
    REF_MISSING = "ref_missing"
    PARENT_MISSING = "parent_missing"
    OWNER_MISSING = "owner_missing"
    INVALID_VALUE = "invalid_value"
    CONSTRAINT_VIOLATION = "constraint_violation"
    DATABASE_ERROR = "database_error"


@dataclass(frozen=True, kw_only=True)
class SkipReason:
    """Why a row was not written. `str()` gives the tally's `code:detail` form."""

    code: SkipCode
    detail: str = ""

    def __str__(self) -> str:
        return f"{self.code}:{self.detail}" if self.detail else f"{self.code}"


def parent_missing(parent: str) -> SkipReason:
    return SkipReason(code=SkipCode.PARENT_MISSING, detail=parent)


def ref_missing(table: str) -> SkipReason:
    return SkipReason(code=SkipCode.REF_MISSING, detail=table)


OWNER_MISSING = SkipReason(code=SkipCode.OWNER_MISSING)
INVALID_VALUE = SkipReason(code=SkipCode.INVALID_VALUE)
CONSTRAINT_VIOLATION = SkipReason(code=SkipCode.CONSTRAINT_VIOLATION)
# Any other refusal, such as a missing grant: skipped so the public write still commits.
DATABASE_ERROR = SkipReason(code=SkipCode.DATABASE_ERROR)
# A title Attio sent that `ref.attio_option_map` cannot resolve yet; the parent still writes.
OPTION_MAP_MISSING = ref_missing("attio_option_map")


@dataclass(frozen=True, kw_only=True)
class MirrorEvent:
    """Who made one business operation and where it came from.

    Each row in the operation adds its own event type and links.
    """

    actor_kind: ActorKind
    source: EventSource
    idempotency_key: str | None = None
    actor_user_id: UUID | None = None
    raw_input_id: UUID | None = None


@dataclass(frozen=True, kw_only=True)
class TallyLine:
    entity: MirrorEntity
    outcome: MirrorOutcome
    reason: str | None
    count: int


class MirrorTally:
    """Counts each mirror outcome per entity, and each skip per reason."""

    def __init__(self) -> None:
        self._counts: Counter[tuple[MirrorEntity, MirrorOutcome, str | None]] = Counter()

    def record(
        self, entity: MirrorEntity, outcome: MirrorOutcome, reason: SkipReason | None = None
    ) -> None:
        self._counts[(entity, outcome, str(reason) if reason else None)] += 1

    def count(
        self, entity: MirrorEntity, outcome: MirrorOutcome, reason: SkipReason | None = None
    ) -> int:
        return self._counts[(entity, outcome, str(reason) if reason else None)]

    def skipped_total(self) -> int:
        return sum(
            n for (_, outcome, _), n in self._counts.items() if outcome is MirrorOutcome.SKIPPED
        )

    def lines(self) -> tuple[TallyLine, ...]:
        return tuple(
            TallyLine(entity=entity, outcome=outcome, reason=reason, count=count)
            for (entity, outcome, reason), count in sorted(
                self._counts.items(), key=lambda item: (item[0][0], item[0][1], item[0][2] or "")
            )
        )


@dataclass(frozen=True, kw_only=True)
class CoreUser:
    attio_workspace_member_id: str
    email: str | None
    full_name: str
    is_active: bool


@dataclass(frozen=True, kw_only=True)
class CoreInteractionStats:
    """The interactions engine's rollup for an organization or a person.

    Actor fields are Attio workspace member ids; the mirror resolves them to users.
    """

    first_interaction_at: datetime | None = None
    last_interaction_at: datetime | None = None
    next_interaction_at: datetime | None = None
    first_email_at: datetime | None = None
    last_email_at: datetime | None = None
    first_calendar_at: datetime | None = None
    last_calendar_at: datetime | None = None
    next_calendar_at: datetime | None = None
    # `email` or `meeting`, or None for any other Attio title.
    last_channel: str | None = None
    last_subject: str | None = None
    last_owner_attio_id: str | None = None
    strongest_connection_attio_id: str | None = None


@dataclass(frozen=True, kw_only=True)
class CoreMandateStats:
    """The interactions engine's rollup for a deal, with the deal's connection strength."""

    last_interaction_at: datetime | None = None
    next_interaction_at: datetime | None = None
    last_subject: str | None = None
    last_owner_attio_id: str | None = None
    connection_strength: str | None = None


@dataclass(frozen=True, kw_only=True)
class CoreOrganization:
    attio_record_id: str
    name: str
    description: str | None = None
    hq_country: str | None = None
    region: str | None = None
    owner_attio_id: str | None = None
    domains: tuple[str, ...] = ()
    # Attio option titles; the mirror resolves them to `ref` codes.
    types: tuple[str, ...] = ()
    sector_focus: tuple[str, ...] = ()
    stage_focus: tuple[str, ...] = ()
    geographic_focus: tuple[str, ...] = ()
    categories: tuple[str, ...] = ()
    relationship_status: str | None = None
    connection_strength: str | None = None
    employee_range: str | None = None
    estimated_arr: str | None = None
    lead_source: str | None = None
    funding_raised_usd: Decimal | None = None
    founded_on: date | None = None
    ticket_size_text: str | None = None
    client_type_text: str | None = None
    logo_url: str | None = None
    linkedin_url: str | None = None
    angellist_url: str | None = None
    facebook_url: str | None = None
    instagram_url: str | None = None
    twitter_url: str | None = None
    twitter_follower_count: int | None = None
    source_place_id: str | None = None
    is_active: bool = True
    avatar_url: str | None = None
    # The id the record had in the old Attio workspace, kept for lookups by that id.
    legacy_attio_id: str | None = None
    interaction_stats: CoreInteractionStats | None = None


@dataclass(frozen=True, kw_only=True)
class CorePerson:
    attio_record_id: str
    full_name: str
    company_attio_id: str | None = None
    owner_attio_id: str | None = None
    emails: tuple[str, ...] = ()
    job_title: str | None = None
    phone: str | None = None
    relationship_status: str | None = None
    connection_strength: str | None = None
    contact_type: str | None = None
    lead_source: str | None = None
    lead_source_detail: str | None = None
    linkedin_url: str | None = None
    angellist_url: str | None = None
    facebook_url: str | None = None
    instagram_url: str | None = None
    twitter_url: str | None = None
    twitter_follower_count: int | None = None
    avatar_url: str | None = None
    legacy_attio_id: str | None = None
    # Attio option titles of the multi-select `role`, resolved to `ref` codes by the mirror.
    # None leaves the person's role links as they are; a tuple replaces them.
    roles: tuple[str, ...] | None = None
    interaction_stats: CoreInteractionStats | None = None


@dataclass(frozen=True, kw_only=True)
class CoreBuyerRole:
    attio_entry_id: str
    organization_attio_id: str
    is_active: bool = True
    # The entry's own `legacy_entry_id` attribute, not `attio_entry_id`; None when Attio has none.
    legacy_entry_id: str | None = None
    model: str | None = None
    mandate_status: str | None = None
    deal_structure: str | None = None
    relationship_warmth: str | None = None
    ebitda_floor_usd: Decimal | None = None
    ebitda_ceiling_usd: Decimal | None = None
    check_size_min_usd: Decimal | None = None
    check_size_max_usd: Decimal | None = None
    ev_ceiling_usd: Decimal | None = None
    estimated_aum_usd: Decimal | None = None
    earnout_tolerance: bool | None = None
    profitable_only: bool | None = None
    investment_strategy: str | None = None
    notes: str | None = None
    acquisition_enrichment: str | None = None
    notable_investments: str | None = None
    key_personnel: str | None = None
    prior_gcc_acquisition: str | None = None
    target_stage_text: str | None = None
    ticket_size_text: str | None = None
    key_contact_attio_id: str | None = None
    last_mandate_briefing_on: date | None = None
    deals_introduced: int | None = None
    deals_converted: int | None = None
    # Attio option titles, resolved to `ref` codes by the mirror.
    target_regions: tuple[str, ...] = ()
    target_countries: tuple[str, ...] = ()
    target_vertical: str | None = None


@dataclass(frozen=True, kw_only=True)
class CoreSellerRole:
    attio_entry_id: str
    organization_attio_id: str
    is_active: bool = True
    # The entry's own `legacy_entry_id` attribute, not `attio_entry_id`; None when Attio has none.
    legacy_entry_id: str | None = None
    # Attio option titles, resolved to `ref` codes by the mirror.
    sectors: tuple[str, ...] = ()
    outreach_tier: str | None = None
    appetite_signal: str | None = None
    relationship_status: str | None = None
    sell_timeline: str | None = None
    last_attempt_channel: str | None = None
    last_attempt_outcome: str | None = None
    last_attempt_on: date | None = None
    re_engage_on: date | None = None
    lead_priority: str | None = None
    quality_check: str | None = None
    funding_stage: str | None = None
    lead_quality_score: Decimal | None = None
    routing_reason: str | None = None
    recommended_referral: str | None = None
    data_consent: bool = False
    include_in_benchmark: bool = False
    years_active: int | None = None
    location_count: int | None = None
    headcount: int | None = None
    days_to_get_paid: int | None = None
    est_revenue_usd: Decimal | None = None
    est_ebitda_usd: Decimal | None = None
    ebitda_adjusted_usd: Decimal | None = None
    owner_salary_usd: Decimal | None = None
    revenue_last_full_year_usd: Decimal | None = None
    revenue_year_before_usd: Decimal | None = None
    annual_rent_cost_usd: Decimal | None = None
    valuation_low_usd: Decimal | None = None
    valuation_mid_usd: Decimal | None = None
    valuation_high_usd: Decimal | None = None
    implied_ev_low_usd: Decimal | None = None
    implied_ev_high_usd: Decimal | None = None
    gross_margin_pct: Decimal | None = None
    ebitda_deducts_salary: bool | None = None
    largest_customer_revenue_pct: Decimal | None = None
    repeat_revenue_pct: Decimal | None = None
    readiness_score: Decimal | None = None
    readiness_band: str | None = None
    benchmark_score: Decimal | None = None
    benchmark_band: str | None = None
    benchmark_quartile: str | None = None
    benchmark_review: str | None = None
    review_note: str | None = None
    headline_flag: str | None = None
    pct_ebitda_margin: Decimal | None = None
    pct_revenue_growth: Decimal | None = None
    pct_revenue_per_employee: Decimal | None = None
    pct_concentration: Decimal | None = None
    pct_gross_margin: Decimal | None = None
    pct_premises_cost: Decimal | None = None
    pct_recurring_revenue: Decimal | None = None
    pct_capital_efficiency: Decimal | None = None
    pct_revenue_scale: Decimal | None = None


@dataclass(frozen=True, kw_only=True)
class CoreMandate:
    """A Deal_V2 record. `side` and `client_attio_id` say who the client is:
    a seller org for `sell`, a buyer org or person for `buy`."""

    attio_record_id: str
    name: str
    owner_attio_id: str | None = None
    # Attio's `created_by` member; the owner when Deal Owner is empty (decided 4 Dec).
    creator_attio_id: str | None = None
    side: str | None = None
    client_attio_id: str | None = None
    stage_title: str | None = None
    status_title: str | None = None
    deal_value_usd: Decimal | None = None
    estimated_deal_value_usd: Decimal | None = None
    start_on: date | None = None
    expiry_on: date | None = None
    contract_signed_on: date | None = None
    exclusivity_on: date | None = None
    expected_close_on: date | None = None
    legacy_attio_id: str | None = None
    interaction_stats: CoreMandateStats | None = None


@dataclass(frozen=True, kw_only=True)
class CorePairDeal:
    """A Deal_V2 record naming both a buyer and a seller: one matching-engine pairing.

    `/find-match` finds sellers for a buyer, so the pairing is a target seller: a
    counterparty on the buyer's buy-side mandate, never a mandate of its own.
    """

    attio_record_id: str
    buyer_attio_id: str
    seller_attio_id: str
    stage_title: str | None = None
    status_title: str | None = None
    owner_attio_id: str | None = None
    creator_attio_id: str | None = None


# A pairing's deal stage, as a mandate stage code, read as how far the target has got.
_COUNTERPARTY_STATUS_BY_STAGE = {
    "lead": "not_contacted",
    "qualified": "not_contacted",
    "general_supply": "not_contacted",
    "engaged": "contacted",
    "mandate_signed": "initial_conversations",
    "preparation": "initial_conversations",
    "outreach": "initial_conversations",
    "non_binding_offers": "loi",
    "due_diligence": "due_diligence",
    "closing": "bidding_offer",
    "closed": "closed",
}


def counterparty_status(stage_code: str, status_code: str) -> str:
    """Passed or Lost ends the pairing; otherwise the stage says how far it got."""
    if status_code in ("passed", "lost"):
        return "passed"
    return _COUNTERPARTY_STATUS_BY_STAGE.get(stage_code, "not_contacted")


@dataclass(frozen=True, kw_only=True)
class CoreNote:
    attio_record_id: str
    note_type: str
    content: str
    primary_role: str | None = None
    noted_at: datetime | None = None
    organization_attio_id: str | None = None
    person_attio_id: str | None = None
    buyer_role_attio_entry_id: str | None = None
    seller_role_attio_entry_id: str | None = None
    legacy_note_id: str | None = None


@dataclass(frozen=True, kw_only=True)
class CoreMeeting:
    """A `comms.meetings` row, keyed on (install_id, local_recording_id)."""

    install_id: str
    local_recording_id: str
    status: str
    occurred_at: datetime
    title: str | None = None
    duration_seconds: int | None = None
    counterparty_role: str | None = None
    organization_attio_id: str | None = None
    attio_note_record_id: str | None = None
    summary_started_at: datetime | None = None
