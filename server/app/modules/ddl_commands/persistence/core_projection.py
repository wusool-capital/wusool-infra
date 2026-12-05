"""Pure mapping from the public `attio_sync` params onto the `core` records.

No I/O here. Parent references stay as Attio ids, which the mirror resolves in
the core schema. Money keeps only USD, since Attio amounts are USD and core
has no currency column.
"""

import hashlib
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

import tldextract
from email_validator import EmailNotValidError, validate_email
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.attio import WebhookEvent
from app.modules.attio.domain.records import AttioRecord
from app.modules.attio.providers.attio import values as v
from app.modules.attio.providers.attio.money import MoneyJson
from app.modules.crm import (
    CoreBuyerRole,
    CoreInteractionStats,
    CoreMandate,
    CoreMandateStats,
    CoreMirrorPort,
    CoreNote,
    CoreOrganization,
    CorePairDeal,
    CorePerson,
    CoreSellerRole,
    CoreUser,
    MirrorEvent,
    MirrorOutcome,
    MirrorTally,
    NoopCoreMirror,
    core_dual_write_enabled,
    core_mirror,
)
from app.modules.ddl_commands.persistence.attio_sync_types import (
    BuyerRoleParams,
    DealParams,
    NoteParams,
    OrganizationParams,
    PersonParams,
    SellerRoleParams,
)
from app.modules.events import RawInput, SqlAlchemyEventRecorder

_logger = logging.getLogger(__name__)

# No suffix-list download: the bundled snapshot keeps mirroring offline and deterministic.
_EXTRACT = tldextract.TLDExtract(suffix_list_urls=())
_DOMAIN = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")
_SCHEME = re.compile(r"^[a-z]+://")


def usd(money: MoneyJson | None) -> Decimal | None:
    """The amount, but only when it is USD. Attio money is USD by construction."""
    if money is None or money["currency"] not in (None, "USD"):
        return None
    return Decimal(str(money["amount"]))


def number(value: float | None) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def registrable_domain(raw: str) -> str | None:
    """`https://www.acme.co.uk/x` -> `acme.co.uk`; None when no registrable domain."""
    host = _SCHEME.sub("", raw.strip().lower()).split("/")[0].split("@")[-1].split(":")[0]
    candidate = _EXTRACT(host).top_domain_under_public_suffix
    return candidate if candidate and _DOMAIN.fullmatch(candidate) else None


def registrable_domains(raw: Iterable[str]) -> tuple[str, ...]:
    """Distinct registrable domains in order, so the first one is the primary."""
    seen: dict[str, None] = {}
    for item in raw:
        domain = registrable_domain(item)
        if domain is not None:
            seen.setdefault(domain, None)
    return tuple(seen)


def normalised_email(raw: str) -> str | None:
    """Lower-cased, validated address; None drops it without failing the record."""
    try:
        return validate_email(raw.strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError:
        return None


def normalised_emails(raw: Iterable[str]) -> tuple[str, ...]:
    seen: dict[str, None] = {}
    for item in raw:
        email = normalised_email(item)
        if email is not None:
            seen.setdefault(email, None)
    return tuple(seen)


def project_user(
    *, attio_workspace_member_id: str, name: str, email: str | None, is_active: bool
) -> CoreUser:
    return CoreUser(
        attio_workspace_member_id=attio_workspace_member_id,
        email=normalised_email(email) if email else None,
        full_name=name,
        is_active=is_active,
    )


_CHANNELS = frozenset({"email", "meeting"})


def _channel(title: str | None) -> str | None:
    """Attio titles the channel `Email` or `Meeting`; core's check takes the lower-case codes."""
    code = title.lower() if title else None
    return code if code in _CHANNELS else None


def project_interaction_stats(
    params: OrganizationParams | PersonParams,
) -> CoreInteractionStats:
    return CoreInteractionStats(
        first_interaction_at=params["first_interaction_at"],
        last_interaction_at=params["last_interaction_at"],
        next_interaction_at=params["next_interaction_at"],
        first_email_at=params["first_email_interaction_at"],
        last_email_at=params["last_email_interaction_at"],
        first_calendar_at=params["first_calendar_interaction_at"],
        last_calendar_at=params["last_calendar_interaction_at"],
        next_calendar_at=params["next_calendar_interaction_at"],
        last_channel=_channel(params["last_interaction_channel"]),
        last_subject=params["last_interaction_subject"],
        last_owner_attio_id=params["last_interaction_owner"],
        strongest_connection_attio_id=params["strongest_connection_user"],
    )


def project_mandate_stats(params: DealParams) -> CoreMandateStats:
    return CoreMandateStats(
        last_interaction_at=params["last_interaction_at"],
        next_interaction_at=params["next_interaction_at"],
        last_subject=params["last_interaction_subject"],
        last_owner_attio_id=params["last_interaction_owner"],
        connection_strength=params["connection_strength"],
    )


def project_organization(params: OrganizationParams) -> CoreOrganization:
    return CoreOrganization(
        attio_record_id=params["attio_id"],
        name=params["name"],
        description=params["description"],
        hq_country=params["hq_country"],
        region=params["region"],
        owner_attio_id=params["owner_attio_id"],
        domains=registrable_domains(params["domains"]),
        types=tuple(params["type"]),
        sector_focus=tuple(params["sector_focus"]),
        stage_focus=tuple(params["stage_focus"]),
        geographic_focus=tuple(params["geographic_focus"]),
        categories=tuple(params["categories"]),
        relationship_status=params["relationship_status"],
        connection_strength=params["connection_strength"],
        employee_range=params["employee_range"],
        estimated_arr=params["estimated_arr"],
        lead_source=params["lead_source"],
        funding_raised_usd=usd(params["funding_raised"]),
        founded_on=params["foundation_date"],
        ticket_size_text=params["ticket_size"],
        client_type_text=params["client_type"],
        logo_url=params["logo_url"],
        linkedin_url=params["linkedin"],
        angellist_url=params["angellist"],
        facebook_url=params["facebook"],
        instagram_url=params["instagram"],
        twitter_url=params["twitter"],
        twitter_follower_count=params["twitter_follower_count"],
        source_place_id=params["source_place_id"],
        is_active=params["is_active"] is not False,
        avatar_url=_attio_text(params["raw_attio"], "avatar_url"),
        legacy_attio_id=_attio_text(params["raw_attio"], "legacy_attio_id"),
        interaction_stats=project_interaction_stats(params),
    )


def project_person(params: PersonParams) -> CorePerson:
    return CorePerson(
        attio_record_id=params["attio_id"],
        full_name=params["name"],
        company_attio_id=params["company_attio_id"],
        owner_attio_id=params["owner_attio_id"],
        emails=normalised_emails(params["email"]),
        job_title=params["job_title"],
        phone=params["phone"],
        relationship_status=params["relationship_status"],
        connection_strength=params["connection_strength"],
        contact_type=params["contact_type"],
        lead_source=params["lead_source"],
        lead_source_detail=params["lead_source_detail"],
        linkedin_url=params["linkedin"],
        angellist_url=params["angellist"],
        facebook_url=params["facebook"],
        instagram_url=params["instagram"],
        twitter_url=params["twitter"],
        twitter_follower_count=params["twitter_follower_count"],
        avatar_url=params["avatar_url"],
        legacy_attio_id=_attio_text(params["raw_attio"], "legacy_attio_id"),
        roles=tuple(v.titles(v.vals(params["raw_attio"]), "role")),
        interaction_stats=project_interaction_stats(params),
    )


def project_buyer_role(params: BuyerRoleParams) -> CoreBuyerRole:
    return CoreBuyerRole(
        attio_entry_id=params["legacy_entry_id"],
        legacy_entry_id=_attio_text(params["raw_attio"], "legacy_entry_id"),
        organization_attio_id=params["org_attio_id"],
        is_active=params["is_active"],
        model=params["model"],
        mandate_status=params["mandate_status"],
        deal_structure=params["deal_structure_tolerance"],
        relationship_warmth=params["relationship_warmth"],
        ebitda_floor_usd=usd(params["ebitda_floor"]),
        ebitda_ceiling_usd=usd(params["ebitda_ceiling"]),
        check_size_min_usd=usd(params["check_size_min"]),
        check_size_max_usd=usd(params["check_size_max"]),
        ev_ceiling_usd=usd(params["ev_ceiling"]),
        estimated_aum_usd=usd(params["estimated_aum"]),
        earnout_tolerance=params["earnout_tolerance"],
        profitable_only=params["profitable_only"],
        investment_strategy=params["investment_strategy"],
        notes=params["notes"],
        acquisition_enrichment=params["acquisition_enrichment"],
        notable_investments=params["notable_investments"],
        key_personnel=params["key_personnel"],
        prior_gcc_acquisition=params["prior_gcc_acquisition"],
        target_stage_text=params["target_stage"],
        ticket_size_text=params["ticket_size"],
        key_contact_attio_id=params["key_contact_attio_id"],
        last_mandate_briefing_on=params["last_mandate_briefing_date"],
        deals_introduced=params["deals_introduced"],
        deals_converted=params["deals_converted"],
        target_regions=tuple(params["target_region"]),
        target_countries=tuple(params["target_country"]),
        target_vertical=params["target_vertical"],
    )


def project_seller_role(params: SellerRoleParams) -> CoreSellerRole:
    return CoreSellerRole(
        attio_entry_id=params["legacy_entry_id"],
        legacy_entry_id=_attio_text(params["raw_attio"], "legacy_entry_id"),
        organization_attio_id=params["org_attio_id"],
        is_active=params["is_active"],
        sectors=tuple(params["sector"]),
        outreach_tier=params["outreach_tier"],
        appetite_signal=params["appetite_signal"],
        relationship_status=params["relationship_status"],
        sell_timeline=params["sell_timeline"],
        last_attempt_channel=params["last_attempt_channel"],
        last_attempt_outcome=params["last_attempt_outcome"],
        last_attempt_on=params["last_attempt_date"],
        re_engage_on=params["re_engage_date"],
        lead_priority=params["lead_priority"],
        quality_check=params["quality_check"],
        funding_stage=params["funding_stage"],
        lead_quality_score=number(params["lead_quality_score"]),
        routing_reason=params["routing_reason"],
        recommended_referral=params["recommended_referral"],
        data_consent=params["data_consent"] is True,
        include_in_benchmark=params["include_in_benchmark"] is True,
        years_active=params["years_active"],
        location_count=params["location_count"],
        headcount=params["headcount"],
        days_to_get_paid=params["days_to_get_paid"],
        est_revenue_usd=usd(params["est_revenue"]),
        est_ebitda_usd=usd(params["est_ebitda"]),
        ebitda_adjusted_usd=usd(params["ebitda_adjusted"]),
        owner_salary_usd=usd(params["owner_salary"]),
        revenue_last_full_year_usd=usd(params["revenue_last_full_year"]),
        revenue_year_before_usd=usd(params["revenue_year_before"]),
        annual_rent_cost_usd=usd(params["annual_rent_cost"]),
        valuation_low_usd=usd(params["valuation_low"]),
        valuation_mid_usd=usd(params["valuation_mid"]),
        valuation_high_usd=usd(params["valuation_high"]),
        implied_ev_low_usd=usd(params["implied_ev_low"]),
        implied_ev_high_usd=usd(params["implied_ev_high"]),
        gross_margin_pct=number(params["gross_margin_pct"]),
        ebitda_deducts_salary=params["ebitda_deducts_salary"],
        largest_customer_revenue_pct=number(params["largest_customer_revenue_pct"]),
        repeat_revenue_pct=number(params["repeat_revenue_pct"]),
        readiness_score=number(params["readiness_score"]),
        readiness_band=params["readiness_band"],
        benchmark_score=number(params["benchmark_score"]),
        benchmark_band=params["benchmark_band"],
        benchmark_quartile=params["benchmark_quartile"],
        benchmark_review=params["benchmark_review"],
        review_note=params["review_note"],
        headline_flag=params["headline_flag"],
        pct_ebitda_margin=number(params["pct_ebitda_margin"]),
        pct_revenue_growth=number(params["pct_revenue_growth"]),
        pct_revenue_per_employee=number(params["pct_revenue_per_employee"]),
        pct_concentration=number(params["pct_concentration"]),
        pct_gross_margin=number(params["pct_gross_margin"]),
        pct_premises_cost=number(params["pct_premises_cost"]),
        pct_recurring_revenue=number(params["pct_recurring_revenue"]),
        pct_capital_efficiency=number(params["pct_capital_efficiency"]),
        pct_revenue_scale=number(params["pct_revenue_scale"]),
    )


def _attio_text(record: AttioRecord, slug: str) -> str | None:
    """A text attribute the public row does not carry; None when Attio has none."""
    value = v.first(v.vals(record), slug)
    return None if value is None else str(value)


def deal_creator(record: AttioRecord) -> str | None:
    """The workspace member who created the record; an API token is not a person."""
    created = v.raw_items(v.vals(record), "created_by")
    if not created or created[0].get("referenced_actor_type") != "workspace-member":
        return None
    return created[0].get("referenced_actor_id")


def project_mandate(params: DealParams) -> CoreMandate | CorePairDeal:
    """A deal's client is its seller when it has one, otherwise its buyer. A deal naming
    both is a `/find-match` pairing, which core keeps as a counterparty."""
    if params["seller_id"] is not None and params["buyer_id"] is not None:
        return CorePairDeal(
            attio_record_id=params["attio_id"],
            buyer_attio_id=params["buyer_id"],
            seller_attio_id=params["seller_id"],
            stage_title=params["stage"],
            status_title=params["deal_status"],
            owner_attio_id=params["owner_attio_id"],
            creator_attio_id=deal_creator(params["raw_attio"]),
        )
    if params["seller_id"] is not None:
        side, client = "sell", params["seller_id"]
    elif params["buyer_id"] is not None:
        side, client = "buy", params["buyer_id"]
    else:
        side, client = None, None
    return CoreMandate(
        attio_record_id=params["attio_id"],
        name=params["name"],
        owner_attio_id=params["owner_attio_id"],
        creator_attio_id=deal_creator(params["raw_attio"]),
        side=side,
        client_attio_id=client,
        stage_title=params["stage"],
        status_title=params["deal_status"],
        deal_value_usd=usd(params["value"]),
        estimated_deal_value_usd=number(params["estimated_deal_value_usd"]),
        start_on=params["mandate_start_date"],
        expiry_on=params["mandate_expiry_date"],
        contract_signed_on=params["contract_signed_date"],
        exclusivity_on=params["exclusivity_date"],
        expected_close_on=params["expected_close_date"],
        legacy_attio_id=_attio_text(params["raw_attio"], "legacy_attio_id"),
        interaction_stats=project_mandate_stats(params),
    )


def project_note(params: NoteParams) -> CoreNote:
    """A note with no `created_at` is held back: core requires `noted_at`."""
    return CoreNote(
        attio_record_id=params["id"],
        note_type=(params["note_type"] or "manual").lower(),
        content=params["content"] or "",
        primary_role=params["primary_role"].lower() if params["primary_role"] else None,
        noted_at=params["created_at"],
        organization_attio_id=params["organization_id"],
        person_attio_id=params["person_id"],
        buyer_role_attio_entry_id=params["buyer_role_entry_id"],
        seller_role_attio_entry_id=params["seller_role_entry_id"],
        legacy_note_id=_attio_text(params["raw_attio"], "legacy_note_id"),
    )


type CoreRecord = (
    CoreUser
    | CoreOrganization
    | CorePerson
    | CoreBuyerRole
    | CoreSellerRole
    | CoreMandate
    | CorePairDeal
    | CoreNote
)


async def write_core(mirror: CoreMirrorPort, record: CoreRecord) -> MirrorOutcome:
    """Routes one projected record to the mirror method for its entity."""
    if isinstance(record, CoreUser):
        return await mirror.upsert_user(record)
    if isinstance(record, CoreOrganization):
        return await mirror.upsert_organization(record)
    if isinstance(record, CorePerson):
        return await mirror.upsert_person(record)
    if isinstance(record, CoreBuyerRole):
        return await mirror.upsert_buyer_role(record)
    if isinstance(record, CoreSellerRole):
        return await mirror.upsert_seller_role(record)
    if isinstance(record, CoreMandate):
        return await mirror.upsert_mandate(record)
    if isinstance(record, CorePairDeal):
        return await mirror.upsert_pair_deal(record)
    return await mirror.upsert_note(record)


@dataclass(frozen=True, kw_only=True)
class BatchMirror:
    """One resync batch: one event key shared by its rows, and the run's tally."""

    event: MirrorEvent
    tally: MirrorTally


def mirror_for_batch(session: AsyncSession, batch: BatchMirror | None) -> CoreMirrorPort:
    """No batch means no mirror: only the resync paths opt in to a batch."""
    if batch is None:
        return NoopCoreMirror()
    return core_mirror(session, batch.event, tally=batch.tally)


class _WebhookIdentity(BaseModel):
    """What identifies an event built without its raw body, as in tests."""

    model_config = ConfigDict(frozen=True)

    event_type: str
    record_id: str | None
    entry_id: str | None


def webhook_event_bytes(event: WebhookEvent) -> bytes:
    """The raw delivery the route kept, else the event's identity as canonical JSON."""
    if event.raw is not None:
        return event.raw
    return (
        _WebhookIdentity(
            event_type=event.event_type,
            record_id=event.id.record_id,
            entry_id=event.id.entry_id,
        )
        .model_dump_json()
        .encode()
    )


async def webhook_mirror(session: AsyncSession, event: WebhookEvent) -> CoreMirrorPort:
    """The mirror for one webhook delivery, keyed on its content so redeliveries reuse the event."""
    if not core_dual_write_enabled():
        return NoopCoreMirror()
    body = webhook_event_bytes(event)
    digest = hashlib.sha256(body).hexdigest()
    try:
        async with session.begin_nested():
            raw_input_id = await SqlAlchemyEventRecorder(session).record_raw_input(
                RawInput(
                    source="attio_webhook",
                    content_type="application/json",
                    body=body,
                    external_id=digest,
                )
            )
    except DBAPIError as exc:
        # The public write must still land; the nightly gap report surfaces the missing core rows.
        _logger.warning(
            "core mirror skipped webhook %s: raw input not stored, sqlstate %s",
            digest,
            getattr(exc.orig, "sqlstate", None),
        )
        return NoopCoreMirror()
    actor_user_id = await _workspace_member_user(session, event)
    return core_mirror(
        session,
        MirrorEvent(
            actor_kind="user" if actor_user_id is not None else "attio",
            actor_user_id=actor_user_id,
            source="attio",
            idempotency_key=f"attio:{digest}",
            raw_input_id=raw_input_id,
        ),
    )


async def _workspace_member_user(session: AsyncSession, event: WebhookEvent) -> UUID | None:
    """The core user behind an edit made in Attio itself; API-token and system edits name no one."""
    actor = event.actor
    if actor is None or actor.type != "workspace-member" or not actor.id:
        return None
    return (
        await session.execute(
            text("SELECT id FROM core.users WHERE attio_workspace_member_id = :member LIMIT 1"),
            {"member": actor.id},
        )
    ).scalar_one_or_none()
