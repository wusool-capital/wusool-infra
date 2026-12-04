"""Fetches one Attio record/entry and upserts it into the matching Postgres
table. Every statement here is idempotent -- safe to re-run for the same
Attio state, in any order, any number of times.

FK references to a row that may not have synced yet (`owner_attio_id`,
`company_attio_id`, etc.) degrade to NULL via `CASE WHEN EXISTS (...)`
rather than failing the whole upsert; a later event or the nightly full
resync fills them in once the row exists. Exception:
`buyer_roles`/`seller_roles.org_attio_id` is `NOT NULL` with no such guard,
so an out-of-order role event fails loudly and retries via the
background-task handler or nightly resync -- `legacy_entry_id`, not
`org_attio_id`, is the actual uniqueness key since the 2026-08-28
pluralization (see `BuyerRole`/`SellerRole`).

All six mirrored tables support soft-delete (`removed_at`), set by the
matching `delete_*` below and cleared again by every upsert's
`removed_at=NULL` when the record reappears. `organizations`/`person` have had
it since 87320bb9dc8d/b7c2e419d5a3; `deals`/`notes`/`buyer_roles`/
`seller_roles` gained it in b8c41e7d09a2, replacing the previous behaviour
where a deletion either sat unrecorded (notes) or was hard-deleted by the
bulk script -- which cascaded into Postgres-only tables and could violate the
unguarded FKs from `notes`/`tool_runs`.

Each entity has a pure params-mapper (`_organization_params`, etc. -- no
I/O) and a thin fetch-then-write wrapper (`sync_organization`, etc.) for the
real-time webhook path. `full_resync.py` calls the mappers directly against
its own bulk page-through instead of going through the wrapper -- see
`upsert_batch_with_retry` for the batched write path it uses to do that.
"""

import json
import logging
from collections.abc import Mapping
from datetime import timedelta
from typing import Any, cast
from uuid import UUID

from sqlalchemy import TextClause, func, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BuyerRole, Deal, Organization, Person, SellerRole
from app.modules.activities import (
    ActivityActor,
    ActivityEvent,
    ActivitySource,
    CrmRecordPayload,
    EventType,
    SqlAlchemyActivityRecorder,
    SqlAlchemyDealStageRecorder,
    SubjectType,
)
from app.modules.attio import AttioClientProtocol, WebhookEvent, owns_record
from app.modules.attio.domain.records import AttioRecord
from app.modules.attio.providers.attio import values as v
from app.modules.attio.providers.attio.retry import (
    get_with_retry,
    patch_with_retry,
    post_with_retry,
)
from app.modules.ddl_commands.persistence.attio_sync_types import (
    BuyerRoleParams,
    DealParams,
    NoteParams,
    OrganizationParams,
    PersonParams,
    SellerRoleParams,
)
from app.modules.ddl_commands.persistence.core_projection import (
    BatchMirror,
    CoreRecord,
    mirror_for_batch,
    project_buyer_role,
    project_mandate,
    project_note,
    project_organization,
    project_person,
    project_seller_role,
    project_user,
    webhook_mirror,
    write_core,
)
from app.modules.ddl_commands.persistence.database import get_sessionmaker
from app.modules.utilities.domain.json_types import JsonObject
from app.modules.utilities.domain.retry import retry_with_backoff

_logger = logging.getLogger("app.modules.ddl_commands.attio_sync")

# The closed set of models this module's batch-upsert machinery
# (`_upsert_batch`/`_CONFLICT_COL`) and `full_resync.py` operate on.
SyncModel = type[Organization] | type[Person] | type[Deal] | type[BuyerRole] | type[SellerRole]


def _j(value: Any) -> str | None:
    return None if value is None else json.dumps(value)


def in_scope(record: AttioRecord) -> bool:
    """Whether this record belongs to this process's half of the single
    shared SOURCE workspace.

    Public rather than underscore-private: the nightly resync
    (`scripts/attio_sync_full_resync.py`) filters its own pages with this
    too, so it is a shared part of this module's surface, not an internal.

    `owns_record` is imported unqualified rather than reached through
    `attio.config` so a test can monkeypatch it on this module in one line,
    the same way the existing tests patch `get_sessionmaker` -- the settings
    object behind it is `lru_cache`d and awkward to swap otherwise.

    A webhook delivery carries only IDs, never values, so every wrapper
    below already re-fetches the record before it can write anything; this
    reads `is_test` out of a response that was being made regardless. No
    extra Attio call, no webhook reconfiguration.
    """
    return owns_record(v.boolean(v.vals(record), "is_test"))


# ---------------------------------------------------------------------------
# activities — one typed row per real-time webhook sync or delete
# ---------------------------------------------------------------------------
#
# Webhook path only -- a nightly full resync touching thousands of unchanged
# records would flood this table if it logged one row per sync too.
# Roles carry the entry id for Attio lookups and the row uuid, as the backfill script does.


def _crm_event_type(webhook_event_type: str) -> EventType:
    if webhook_event_type.endswith(".created"):
        return EventType.CRM_RECORD_CREATED
    if webhook_event_type.endswith(".deleted"):
        return EventType.CRM_RECORD_DELETED
    return EventType.CRM_RECORD_UPDATED


def _actor(event: WebhookEvent) -> ActivityActor:
    actor = event.actor
    return ActivityActor.attio(actor.type if actor else None, actor.id if actor else None)


async def _log_activity(
    session: AsyncSession,
    event: WebhookEvent,
    subject_type: SubjectType,
    *,
    object_slug: str,
    subject_attio_id: str | None = None,
    subject_uuid: UUID | None = None,
) -> None:
    await SqlAlchemyActivityRecorder(session).record(
        ActivityEvent(
            subject_type=subject_type,
            event_type=_crm_event_type(event.event_type),
            source=ActivitySource.ATTIO_WEBHOOK,
            actor=_actor(event),
            payload=CrmRecordPayload(attio_event_type=event.event_type, attio_object=object_slug),
            subject_attio_id=subject_attio_id,
            subject_uuid=subject_uuid,
        )
    )


# ---------------------------------------------------------------------------
# users (workspace members) -- full-refresh only, no real-time event
# ---------------------------------------------------------------------------
#
# No single-member GET endpoint exists to re-fetch just one workspace member,
# and membership changes rarely -- not worth a webhook path. Called only by
# full_resync.py.

_USER_UPSERT = text(
    """
    INSERT INTO users(attio_id, name, email, access, active, raw_attio)
    VALUES (:attio_id, :name, :email, :access, :active, CAST(:raw_attio AS jsonb))
    ON CONFLICT (attio_id) DO UPDATE SET
        name=excluded.name, email=excluded.email, access=excluded.access,
        active=excluded.active, raw_attio=excluded.raw_attio, updated_at=now()
    """
)


async def sync_all_users(client: AttioClientProtocol, batch: BatchMirror | None = None) -> int:
    response = await get_with_retry(client, "/workspace_members")
    members = response.get("data", [])
    count = 0
    async with get_sessionmaker()() as session:
        mirror = mirror_for_batch(session, batch)
        for m in members:
            mid = str(
                (m.get("id") or {}).get("workspace_member_id")
                or m.get("workspace_member_id")
                or m.get("id")
                or ""
            )
            if not mid:
                continue
            name = (
                m.get("name")
                or " ".join(x for x in (m.get("first_name"), m.get("last_name")) if x)
                or m.get("email_address")
                or mid
            )
            await session.execute(
                _USER_UPSERT,
                {
                    "attio_id": mid,
                    "name": name,
                    "email": m.get("email_address"),
                    "access": m.get("access_level"),
                    "active": not bool(m.get("is_suspended")),
                    "raw_attio": _j(m),
                },
            )
            await write_core(
                mirror,
                project_user(
                    attio_workspace_member_id=mid,
                    name=name,
                    email=m.get("email_address"),
                    is_active=not bool(m.get("is_suspended")),
                ),
            )
            count += 1
        await session.commit()
    return count


# ---------------------------------------------------------------------------
# organizations
# ---------------------------------------------------------------------------

_ORG_UPSERT = text(
    """
    INSERT INTO organizations(
        attio_id, name, description, type, client_type, sector_focus, stage_focus,
        geographic_focus, hq_country, region, domains, categories, relationship_status,
        connection_strength, owner_attio_id, last_interaction_at, funding_raised,
        estimated_arr, angellist, facebook, instagram, twitter, twitter_follower_count,
        foundation_date, ticket_size, lead_source, lead_source_detail, employee_range,
        linkedin, logo_url, is_active, source_place_id, raw_attio,
        first_interaction_at, next_interaction_at, first_email_interaction_at,
        last_email_interaction_at, first_calendar_interaction_at, last_calendar_interaction_at,
        next_calendar_interaction_at, last_interaction_channel, last_interaction_subject,
        last_interaction_owner, strongest_connection_user
    ) VALUES (
        :attio_id, :name, :description, :type, :client_type, :sector_focus, :stage_focus,
        :geographic_focus, :hq_country, :region, :domains, :categories, :relationship_status,
        :connection_strength,
        CASE WHEN EXISTS (SELECT 1 FROM users WHERE attio_id = :owner_attio_id)
             THEN :owner_attio_id ELSE NULL END,
        :last_interaction_at, CAST(:funding_raised AS jsonb), :estimated_arr,
        :angellist, :facebook, :instagram, :twitter, :twitter_follower_count,
        :foundation_date, :ticket_size, :lead_source, :lead_source_detail, :employee_range,
        :linkedin, :logo_url, :is_active, :source_place_id,
        CAST(:raw_attio AS jsonb),
        :first_interaction_at, :next_interaction_at, :first_email_interaction_at,
        :last_email_interaction_at, :first_calendar_interaction_at, :last_calendar_interaction_at,
        :next_calendar_interaction_at, :last_interaction_channel, :last_interaction_subject,
        CASE WHEN EXISTS (SELECT 1 FROM users WHERE attio_id = :last_interaction_owner)
             THEN :last_interaction_owner ELSE NULL END,
        CASE WHEN EXISTS (SELECT 1 FROM users WHERE attio_id = :strongest_connection_user)
             THEN :strongest_connection_user ELSE NULL END
    )
    ON CONFLICT (attio_id) DO UPDATE SET
        name=excluded.name, description=excluded.description, type=excluded.type,
        client_type=excluded.client_type, sector_focus=excluded.sector_focus,
        stage_focus=excluded.stage_focus, geographic_focus=excluded.geographic_focus,
        hq_country=excluded.hq_country, region=excluded.region, domains=excluded.domains,
        categories=excluded.categories, relationship_status=excluded.relationship_status,
        connection_strength=excluded.connection_strength, owner_attio_id=excluded.owner_attio_id,
        last_interaction_at=excluded.last_interaction_at, funding_raised=excluded.funding_raised,
        estimated_arr=excluded.estimated_arr, angellist=excluded.angellist,
        facebook=excluded.facebook, instagram=excluded.instagram, twitter=excluded.twitter,
        twitter_follower_count=excluded.twitter_follower_count,
        foundation_date=excluded.foundation_date, ticket_size=excluded.ticket_size,
        lead_source=excluded.lead_source, lead_source_detail=excluded.lead_source_detail,
        employee_range=excluded.employee_range,
        linkedin=excluded.linkedin, logo_url=excluded.logo_url,
        is_active=excluded.is_active,
        source_place_id=COALESCE(excluded.source_place_id, organizations.source_place_id),
        first_interaction_at=excluded.first_interaction_at,
        next_interaction_at=excluded.next_interaction_at,
        first_email_interaction_at=excluded.first_email_interaction_at,
        last_email_interaction_at=excluded.last_email_interaction_at,
        first_calendar_interaction_at=excluded.first_calendar_interaction_at,
        last_calendar_interaction_at=excluded.last_calendar_interaction_at,
        next_calendar_interaction_at=excluded.next_calendar_interaction_at,
        last_interaction_channel=excluded.last_interaction_channel,
        last_interaction_subject=excluded.last_interaction_subject,
        last_interaction_owner=excluded.last_interaction_owner,
        strongest_connection_user=excluded.strongest_connection_user,
        raw_attio=excluded.raw_attio,
        updated_at=now(), removed_at=NULL
    """
)


def _organization_params(data: AttioRecord) -> OrganizationParams:
    """Pure mapping from one Attio organization record (whether from a
    single-record GET or a `/records/query` bulk page -- same `values`
    shape either way, see `values.py`'s module docstring) to Postgres
    upsert params. JSONB-typed values (`funding_raised`, `raw_attio`) come
    back as native dicts here, not pre-serialized JSON strings -- callers
    executing the raw-SQL `text()` statement above must run them through
    `_j()` first (see `_for_text_sql`); the batched ORM path
    (`upsert_batch_with_retry`) takes native dicts directly.
    """
    values = v.vals(data)
    rid = v.record_id(data)
    return {
        "attio_id": rid,
        "name": v.first(values, "name") or f"Unnamed Organization [{rid}]",
        "description": v.first(values, "description"),
        "type": v.titles(values, "type"),
        # client_type is multi-select on SOURCE Attio (e.g. a company can be
        # both "Fundraising" and "M&A") -- v.first() silently dropped every
        # value past the first. Postgres's client_type column is plain text
        # (not an array like type/sector_focus/categories), so every
        # selected value is comma-joined into it instead, matching
        # person.role's existing join pattern. Per-manager request,
        # 2026-08-31.
        "client_type": ", ".join(v.titles(values, "client_type")) or None,
        "sector_focus": v.titles(values, "sector_focus"),
        "stage_focus": v.titles(values, "stage_focus"),
        "geographic_focus": v.titles(values, "geographic_focus"),
        "hq_country": v.first(values, "hq_country"),
        # No SOURCE counterpart -- written into Attio by tooling, mirrored
        # down here. Free text, so no title/option extraction.
        "region": v.first(values, "region"),
        "domains": v.domains(values),
        "categories": v.titles(values, "categories"),
        "relationship_status": v.first(values, "relationship_status"),
        "connection_strength": v.first(values, "connection_strength"),
        "owner_attio_id": v.actor(values, "owner"),
        "last_interaction_at": v.timestamp(values, "last_interaction_at"),
        "first_interaction_at": v.timestamp(values, "first_interaction_at"),
        "next_interaction_at": v.timestamp(values, "next_interaction_at"),
        "first_email_interaction_at": v.timestamp(values, "first_email_interaction_at"),
        "last_email_interaction_at": v.timestamp(values, "last_email_interaction_at"),
        "first_calendar_interaction_at": v.timestamp(values, "first_calendar_interaction_at"),
        "last_calendar_interaction_at": v.timestamp(values, "last_calendar_interaction_at"),
        "next_calendar_interaction_at": v.timestamp(values, "next_calendar_interaction_at"),
        "last_interaction_channel": v.first(values, "last_interaction_channel"),
        "last_interaction_subject": v.first(values, "last_interaction_subject"),
        "last_interaction_owner": v.actor(values, "last_interaction_owner"),
        "strongest_connection_user": v.actor(values, "strongest_connection_user"),
        "funding_raised": v.money(values, "funding_raised"),
        "estimated_arr": v.first(values, "estimated_arr"),
        "raw_attio": data,
        "angellist": v.first(values, "angellist"),
        "facebook": v.first(values, "facebook"),
        "instagram": v.first(values, "instagram"),
        "twitter": v.first(values, "twitter"),
        "twitter_follower_count": v.integer(values, "twitter_follower_count"),
        "foundation_date": v.date(values, "foundation_date"),
        "ticket_size": v.first(values, "ticket_size"),
        "lead_source": v.first(values, "lead_source"),
        # Single-select in Attio, so `first` -- crm-sync already collapsed
        # SOURCE's multiselect to the most recent tool before writing it there.
        "lead_source_detail": v.first(values, "lead_source_detail"),
        # Until 2026-09-16 only `sync-source-to-prod.ps1` wrote this, so the
        # nightly left it to drift and retiring that script would have stopped
        # it being written at all. Nullable on both sides: an organization that
        # predates the flag has no value rather than a false one.
        "is_active": v.boolean(values, "is_active"),
        "employee_range": v.first(values, "employee_range"),
        "linkedin": v.first(values, "linkedin"),
        "logo_url": v.first(values, "logo_url"),
        "source_place_id": v.first(values, "source_place_id"),
    }


async def sync_organization(
    client: AttioClientProtocol, record_id: str, event: WebhookEvent
) -> None:
    fetched = await get_with_retry(client, f"/objects/organizations/records/{record_id}")
    if not in_scope(fetched["data"]):
        _logger.info("skipping out-of-scope organization %s", record_id)
        return
    params = _organization_params(fetched["data"])
    async with get_sessionmaker()() as session:
        await session.execute(_ORG_UPSERT, _for_text_sql("organizations", params))
        await write_core(await webhook_mirror(session, event), project_organization(params))
        await _log_activity(
            session,
            event,
            SubjectType.ORGANIZATION,
            object_slug="organizations",
            subject_attio_id=params["attio_id"],
        )
        await session.commit()


async def delete_organization(record_id: str, event: WebhookEvent) -> None:
    async with get_sessionmaker()() as session:
        removed = (
            await session.execute(
                text(
                    "UPDATE organizations SET removed_at = now() "
                    "WHERE attio_id = :attio_id RETURNING attio_id"
                ),
                {"attio_id": record_id},
            )
        ).scalar_one_or_none()
        await (await webhook_mirror(session, event)).remove_organization(record_id)
        if removed is not None:
            await _log_activity(
                session,
                event,
                SubjectType.ORGANIZATION,
                object_slug="organizations",
                subject_attio_id=removed,
            )
        await session.commit()


# ---------------------------------------------------------------------------
# person
# ---------------------------------------------------------------------------

_PERSON_UPSERT = text(
    """
    INSERT INTO person(
        attio_id, name, role, company_attio_id, email, linkedin, relationship_status,
        connection_strength, owner_attio_id, last_interaction_at, job_title, contact_type,
        phone, avatar_url, angellist, facebook, instagram, twitter, twitter_follower_count,
        raw_attio,
        first_interaction_at, next_interaction_at, first_email_interaction_at,
        last_email_interaction_at, first_calendar_interaction_at, last_calendar_interaction_at,
        next_calendar_interaction_at, last_interaction_channel, last_interaction_subject,
        last_interaction_owner, strongest_connection_user, lead_source, lead_source_detail
    ) VALUES (
        :attio_id, :name, :role,
        CASE WHEN EXISTS (SELECT 1 FROM organizations WHERE attio_id = :company_attio_id)
             THEN :company_attio_id ELSE NULL END,
        :email, :linkedin, :relationship_status, :connection_strength,
        CASE WHEN EXISTS (SELECT 1 FROM users WHERE attio_id = :owner_attio_id)
             THEN :owner_attio_id ELSE NULL END,
        :last_interaction_at, :job_title, :contact_type, :phone, :avatar_url,
        :angellist, :facebook, :instagram, :twitter, :twitter_follower_count,
        CAST(:raw_attio AS jsonb),
        :first_interaction_at, :next_interaction_at, :first_email_interaction_at,
        :last_email_interaction_at, :first_calendar_interaction_at, :last_calendar_interaction_at,
        :next_calendar_interaction_at, :last_interaction_channel, :last_interaction_subject,
        CASE WHEN EXISTS (SELECT 1 FROM users WHERE attio_id = :last_interaction_owner)
             THEN :last_interaction_owner ELSE NULL END,
        CASE WHEN EXISTS (SELECT 1 FROM users WHERE attio_id = :strongest_connection_user)
             THEN :strongest_connection_user ELSE NULL END,
        :lead_source, :lead_source_detail
    )
    ON CONFLICT (attio_id) DO UPDATE SET
        name=excluded.name, role=excluded.role, company_attio_id=excluded.company_attio_id,
        email=excluded.email, linkedin=excluded.linkedin,
        relationship_status=excluded.relationship_status,
        connection_strength=excluded.connection_strength, owner_attio_id=excluded.owner_attio_id,
        last_interaction_at=excluded.last_interaction_at, job_title=excluded.job_title,
        contact_type=excluded.contact_type, phone=excluded.phone,
        avatar_url=excluded.avatar_url, angellist=excluded.angellist,
        facebook=excluded.facebook, instagram=excluded.instagram, twitter=excluded.twitter,
        twitter_follower_count=excluded.twitter_follower_count,
        first_interaction_at=excluded.first_interaction_at,
        next_interaction_at=excluded.next_interaction_at,
        first_email_interaction_at=excluded.first_email_interaction_at,
        last_email_interaction_at=excluded.last_email_interaction_at,
        first_calendar_interaction_at=excluded.first_calendar_interaction_at,
        last_calendar_interaction_at=excluded.last_calendar_interaction_at,
        next_calendar_interaction_at=excluded.next_calendar_interaction_at,
        last_interaction_channel=excluded.last_interaction_channel,
        last_interaction_subject=excluded.last_interaction_subject,
        last_interaction_owner=excluded.last_interaction_owner,
        strongest_connection_user=excluded.strongest_connection_user,
        lead_source=excluded.lead_source, lead_source_detail=excluded.lead_source_detail,
        raw_attio=excluded.raw_attio, updated_at=now(), removed_at=NULL
    """
)


def _person_params(data: AttioRecord) -> PersonParams:
    values = v.vals(data)
    rid = v.record_id(data)
    roles = v.titles(values, "role") or v.titles(values, "job_title")
    return {
        "attio_id": rid,
        "name": v.first(values, "name") or f"Unnamed Person [{rid}]",
        "role": ", ".join(roles) or v.first(values, "role"),
        "company_attio_id": v.ref(values, "company"),
        # A single plain "email" text field, not Attio's multi-valued
        # email_addresses type -- verified against the object's full
        # attribute list, 2026-09-07. Postgres's column is an array, so a
        # present value is wrapped and an absent one is empty, not [None].
        "email": [str(v.first(values, "email"))] if v.first(values, "email") else [],
        "linkedin": v.first(values, "linkedin"),
        "relationship_status": v.first(values, "relationship_status"),
        "connection_strength": v.first(values, "connection_strength"),
        "owner_attio_id": v.actor(values, "owner"),
        "last_interaction_at": v.timestamp(values, "last_interaction_at"),
        "first_interaction_at": v.timestamp(values, "first_interaction_at"),
        "next_interaction_at": v.timestamp(values, "next_interaction_at"),
        "first_email_interaction_at": v.timestamp(values, "first_email_interaction_at"),
        "last_email_interaction_at": v.timestamp(values, "last_email_interaction_at"),
        "first_calendar_interaction_at": v.timestamp(values, "first_calendar_interaction_at"),
        "last_calendar_interaction_at": v.timestamp(values, "last_calendar_interaction_at"),
        "next_calendar_interaction_at": v.timestamp(values, "next_calendar_interaction_at"),
        "last_interaction_channel": v.first(values, "last_interaction_channel"),
        "last_interaction_subject": v.first(values, "last_interaction_subject"),
        "last_interaction_owner": v.actor(values, "last_interaction_owner"),
        "strongest_connection_user": v.actor(values, "strongest_connection_user"),
        "lead_source": v.first(values, "lead_source"),
        "lead_source_detail": v.first(values, "lead_source_detail"),
        "job_title": v.first(values, "job_title"),
        "contact_type": v.first(values, "contact_type"),
        "phone": v.first(values, "phone"),
        "avatar_url": v.first(values, "avatar_url"),
        "angellist": v.first(values, "angellist"),
        "facebook": v.first(values, "facebook"),
        "instagram": v.first(values, "instagram"),
        "twitter": v.first(values, "twitter"),
        "twitter_follower_count": v.integer(values, "twitter_follower_count"),
        "raw_attio": data,
    }


async def sync_person(client: AttioClientProtocol, record_id: str, event: WebhookEvent) -> None:
    fetched = await get_with_retry(client, f"/objects/person/records/{record_id}")
    if not in_scope(fetched["data"]):
        _logger.info("skipping out-of-scope person %s", record_id)
        return
    params = _person_params(fetched["data"])
    async with get_sessionmaker()() as session:
        await session.execute(_PERSON_UPSERT, _for_text_sql("person", params))
        await write_core(await webhook_mirror(session, event), project_person(params))
        await _log_activity(
            session,
            event,
            SubjectType.PERSON,
            object_slug="person",
            subject_attio_id=params["attio_id"],
        )
        await session.commit()


async def delete_person(record_id: str, event: WebhookEvent) -> None:
    async with get_sessionmaker()() as session:
        removed = (
            await session.execute(
                text(
                    "UPDATE person SET removed_at = now() "
                    "WHERE attio_id = :attio_id RETURNING attio_id"
                ),
                {"attio_id": record_id},
            )
        ).scalar_one_or_none()
        await (await webhook_mirror(session, event)).remove_person(record_id)
        if removed is not None:
            await _log_activity(
                session,
                event,
                SubjectType.PERSON,
                object_slug="person",
                subject_attio_id=removed,
            )
        await session.commit()


# ---------------------------------------------------------------------------
# deals
# ---------------------------------------------------------------------------

_DEAL_UPSERT = text(
    """
    INSERT INTO deals(
        attio_id, name, stage, stage_changed_at, deal_status, time_in_stage,
        last_interaction_at, next_interaction_at, last_interaction_subject,
        last_interaction_owner, connection_strength,
        buyer_organization_attio_id,
        buyer_person_attio_id, seller_organization_attio_id, owner_attio_id, value,
        teaser_status, nda_count, cim_ready, deal_memo_ready, contract_signed_date,
        exclusivity_date, data_room_substatus, nda_status,
        estimated_deal_value_usd, expected_close_date, fee, assigned_advisor,
        deal_type, universe_constructed, universe_size, shortlist_approved,
        shortlist_size, tier1_contacted, responses, counterparty_interested,
        mandate_start_date, mandate_expiry_date, retainer_amount,
        source_mandate_entry_id, raw_attio
    ) VALUES (
        :attio_id, :name, :stage, :stage_changed_at, :deal_status, :time_in_stage,
        :last_interaction_at, :next_interaction_at, :last_interaction_subject,
        CASE WHEN EXISTS (SELECT 1 FROM users WHERE attio_id = :last_interaction_owner)
             THEN :last_interaction_owner ELSE NULL END,
        :connection_strength,
        CASE WHEN EXISTS (SELECT 1 FROM organizations WHERE attio_id = :buyer_id)
             THEN :buyer_id ELSE NULL END,
        CASE WHEN EXISTS (SELECT 1 FROM person WHERE attio_id = :buyer_id)
             THEN :buyer_id ELSE NULL END,
        CASE WHEN EXISTS (SELECT 1 FROM organizations WHERE attio_id = :seller_id)
             THEN :seller_id ELSE NULL END,
        CASE WHEN EXISTS (SELECT 1 FROM users WHERE attio_id = :owner_attio_id)
             THEN :owner_attio_id ELSE NULL END,
        CAST(:value AS jsonb), :teaser_status, :nda_count, :cim_ready, :deal_memo_ready,
        :contract_signed_date, :exclusivity_date, :data_room_substatus,
        :nda_status, :estimated_deal_value_usd, :expected_close_date, :fee,
        :assigned_advisor, :deal_type, COALESCE(:universe_constructed, false),
        :universe_size, COALESCE(:shortlist_approved, false), :shortlist_size,
        :tier1_contacted, :responses, :counterparty_interested,
        :mandate_start_date, :mandate_expiry_date, CAST(:retainer_amount AS jsonb),
        :source_mandate_entry_id, CAST(:raw_attio AS jsonb)
    )
    ON CONFLICT (attio_id) DO UPDATE SET
        name=excluded.name, stage=excluded.stage, stage_changed_at=excluded.stage_changed_at,
        deal_status=excluded.deal_status, time_in_stage=excluded.time_in_stage,
        last_interaction_at=excluded.last_interaction_at,
        next_interaction_at=excluded.next_interaction_at,
        last_interaction_subject=excluded.last_interaction_subject,
        last_interaction_owner=excluded.last_interaction_owner,
        connection_strength=excluded.connection_strength,
        buyer_organization_attio_id=excluded.buyer_organization_attio_id,
        buyer_person_attio_id=excluded.buyer_person_attio_id,
        seller_organization_attio_id=excluded.seller_organization_attio_id,
        owner_attio_id=excluded.owner_attio_id, value=excluded.value,
        teaser_status=excluded.teaser_status, nda_count=excluded.nda_count,
        cim_ready=excluded.cim_ready, deal_memo_ready=excluded.deal_memo_ready,
        contract_signed_date=excluded.contract_signed_date,
        exclusivity_date=excluded.exclusivity_date,
        data_room_substatus=excluded.data_room_substatus, nda_status=excluded.nda_status,
        estimated_deal_value_usd=excluded.estimated_deal_value_usd,
        expected_close_date=excluded.expected_close_date, fee=excluded.fee,
        assigned_advisor=excluded.assigned_advisor, deal_type=excluded.deal_type,
        universe_constructed=excluded.universe_constructed,
        universe_size=excluded.universe_size,
        shortlist_approved=excluded.shortlist_approved,
        shortlist_size=excluded.shortlist_size, tier1_contacted=excluded.tier1_contacted,
        responses=excluded.responses, counterparty_interested=excluded.counterparty_interested,
        mandate_start_date=excluded.mandate_start_date,
        mandate_expiry_date=excluded.mandate_expiry_date,
        retainer_amount=excluded.retainer_amount,
        source_mandate_entry_id=excluded.source_mandate_entry_id,
        raw_attio=excluded.raw_attio,
        updated_at=now(), removed_at=NULL
    """
)


def _days_to_interval(days: float | None) -> timedelta | None:
    """Attio reports time-in-stage as a number of days; Postgres stores an
    interval. Returns None for a missing value so the column stays NULL rather
    than becoming a spurious zero-length interval."""
    return None if days is None else timedelta(days=float(days))


def _deal_params(data: AttioRecord) -> DealParams:
    values = v.vals(data)
    rid = v.record_id(data)
    buyer_id = v.ref(values, "buyer_id")
    seller_id = v.ref(values, "seller_id")
    return {
        "attio_id": rid,
        # Deal_V2 prefixes these four: deal_name/deal_stage/deal_owner/
        # deal_value, with no unprefixed equivalent. Verified against the
        # object's full attribute list, 2026-09-07.
        "name": v.first(values, "deal_name") or f"Unnamed Deal [{rid}]",
        "stage": v.first(values, "deal_stage"),
        "stage_changed_at": v.timestamp(values, "stage_changed_at"),
        "deal_status": v.first(values, "deal_status"),
        # AZM-159 PR 6: rolled up into Attio by the interactions engine, mirrored here.
        "last_interaction_at": v.timestamp(values, "last_interaction_at"),
        "next_interaction_at": v.timestamp(values, "next_interaction_at"),
        "last_interaction_subject": v.first(values, "last_interaction_subject"),
        "last_interaction_owner": v.actor(values, "last_interaction_owner"),
        "connection_strength": v.first(values, "connection_strength"),
        # Attio's attribute is "Time In Stage (Days)", a plain number; the
        # Postgres column is an interval. Converting here rather than binding
        # the bare number, which Postgres would read as microseconds.
        "time_in_stage": _days_to_interval(v.number(values, "time_in_stage")),
        # Resolved against the real tables below, at write time, since a
        # buyer/seller id here can point at either an organization or a
        # person depending on the deal -- see the CASE WHEN EXISTS guards in
        # `_DEAL_UPSERT` and the equivalent per-row check in `_deal_fk_params`.
        "buyer_id": buyer_id,
        "seller_id": seller_id,
        "owner_attio_id": v.actor(values, "deal_owner"),
        "value": v.money(values, "deal_value"),
        "teaser_status": v.first(values, "teaser_status"),
        "nda_count": int(v.number(values, "nda_count") or 0),
        "cim_ready": v.boolean(values, "cim_ready"),
        "deal_memo_ready": v.boolean(values, "deal_memo_ready"),
        "contract_signed_date": v.date(values, "contract_signed_date"),
        "exclusivity_date": v.date(values, "exclusivity_date"),
        "data_room_substatus": v.first(values, "data_room_substatus"),
        "nda_status": v.first(values, "nda_status"),
        "estimated_deal_value_usd": v.number(values, "estimated_deal_value_usd"),
        "expected_close_date": v.date(values, "expected_close_date"),
        "fee": v.number(values, "fee"),
        "assigned_advisor": v.titles(values, "assigned_advisor"),
        # Merged in from the retired Mandates list, 2026-08-23 (see
        # migration-decisions.json and the Wusool Schema Handover artifact).
        # Attio slugs stayed start_date/expiry_date -- only the display
        # titles changed to "Mandate Start/Expiry Date", disambiguating them
        # from contract_signed_date/exclusivity_date/expected_close_date
        # above. Postgres columns use the disambiguated name directly.
        "deal_type": v.first(values, "deal_type"),
        "universe_constructed": v.boolean(values, "universe_constructed") or False,
        "universe_size": v.integer(values, "universe_size"),
        "shortlist_approved": v.boolean(values, "shortlist_approved") or False,
        "shortlist_size": v.integer(values, "shortlist_size"),
        "tier1_contacted": v.integer(values, "tier1_contacted"),
        "responses": v.integer(values, "responses"),
        "counterparty_interested": v.integer(values, "counterparty_interested"),
        "mandate_start_date": v.date(values, "start_date"),
        "mandate_expiry_date": v.date(values, "expiry_date"),
        "retainer_amount": v.money(values, "retainer_amount"),
        "source_mandate_entry_id": v.first(values, "source_mandate_entry_id"),
        "raw_attio": data,
    }


async def sync_deal(client: AttioClientProtocol, record_id: str, event: WebhookEvent) -> None:
    """Fetches from SOURCE's custom Deal_V2 object, api_slug "deal"
    (singular). The standard plural "deals" object also exists in SOURCE but
    is legacy and out of scope -- it carries no `is_test` attribute, so it
    cannot be assigned to an environment at all. The Postgres table this
    writes to is still named `deals`; that is unrelated to the Attio slug."""
    fetched = await get_with_retry(client, f"/objects/deal/records/{record_id}")
    if not in_scope(fetched["data"]):
        _logger.info("skipping out-of-scope deal %s", record_id)
        return
    params = _deal_params(fetched["data"])
    async with get_sessionmaker()() as session:
        stages = SqlAlchemyDealStageRecorder(session)
        # Locked read of the old stage, so a concurrent approval cannot double-record.
        previous_stage = await stages.current_stage(params["attio_id"])
        await session.execute(_DEAL_UPSERT, _for_text_sql("deals", params))
        await write_core(await webhook_mirror(session, event), project_mandate(params))
        await stages.record_change(
            deal_attio_id=params["attio_id"],
            previous_stage=previous_stage,
            new_stage=params["stage"],
            actor=_actor(event),
            source=ActivitySource.ATTIO_WEBHOOK,
            occurred_at=params["stage_changed_at"],
        )
        await _log_activity(
            session,
            event,
            SubjectType.DEAL,
            object_slug="deal",
            subject_attio_id=params["attio_id"],
        )
        await session.commit()


async def delete_deal(record_id: str, event: WebhookEvent) -> None:
    async with get_sessionmaker()() as session:
        removed = (
            await session.execute(
                text(
                    "UPDATE deals SET removed_at = now() "
                    "WHERE attio_id = :attio_id RETURNING attio_id"
                ),
                {"attio_id": record_id},
            )
        ).scalar_one_or_none()
        await (await webhook_mirror(session, event)).remove_mandate(record_id)
        if removed is not None:
            await _log_activity(
                session,
                event,
                SubjectType.DEAL,
                object_slug="deal",
                subject_attio_id=removed,
            )
        await session.commit()


# ---------------------------------------------------------------------------
# buyer_role / seller_role — duplicate-aware via `is_active`
# ---------------------------------------------------------------------------


async def _fetch_siblings(
    client: AttioClientProtocol, list_slug: str, org_id: str
) -> list[AttioRecord]:
    """Every entry in `list_slug` whose parent is `org_id`. Pages the whole
    list and filters client-side (see `dispatch.py`'s module docstring for
    why — Attio's parent-record filter syntax wasn't confirmed reliable
    enough to bet a write-back on), same technique `sync-postgres.ps1` and
    `crm-sync/scripts/_internal/lists.ps1` already use successfully. Used by
    the webhook path only -- `full_resync.py` already has every entry from
    its own page-through and groups siblings itself (see
    `group_entries_by_org`), so it calls `_reconcile_active_entry` directly
    with a siblings list instead of going through this."""
    siblings: list[AttioRecord] = []
    offset = 0
    while True:
        response = await post_with_retry(
            client, f"/lists/{list_slug}/entries/query", {"limit": 500, "offset": offset}
        )
        page = response.get("data", [])
        siblings.extend(e for e in page if v.parent_id(e) == org_id)
        if len(page) < 500:
            return siblings
        offset += 500


def group_entries_by_org(entries: list[AttioRecord]) -> dict[str, list[AttioRecord]]:
    """Groups a list-wide page-through's entries by parent org id — lets
    `full_resync.py` compute every org's full sibling list from the one pass
    it already makes, instead of `_reconcile_active_entry` re-paging the
    whole list once per org."""
    by_org: dict[str, list[AttioRecord]] = {}
    for entry in entries:
        by_org.setdefault(v.parent_id(entry), []).append(entry)
    return by_org


def vertical_key(list_slug: str, entry: AttioRecord) -> str | None:
    """A buyer is one role per (org, target_vertical), so `is_active` is
    reconciled within a vertical -- across the org, a split buyer would lose
    every vertical but one. Other lists reconcile per org (`None` = one
    group), and so does a buyer_role whose vertical is still unset."""
    if list_slug != "buyer_role":
        return None
    return cast(str | None, v.first(v.vals(entry), "target_vertical"))


async def _reconcile_active_entry(
    client: AttioClientProtocol, list_slug: str, siblings: list[AttioRecord]
) -> list[tuple[AttioRecord, bool]]:
    """Ensures exactly one entry per `vertical_key` group among `siblings`
    (all belonging to the same org) is `is_active`, flipping Attio's own
    flags (not just Postgres's) if needed — `is_active` is a real Attio field
    other consumers read too, so the correction has to land there, not just
    in our mirror. Newest `created_at` wins its group, the same tiebreak
    `lists.ps1` already applies elsewhere.

    Postgres mirrors every SOURCE Attio entry now, one row each keyed by
    `legacy_entry_id` (buyer_roles/seller_roles' 2026-08-28 pluralization --
    `org_attio_id` is no longer unique) rather than collapsing to a single
    row per org, so this returns every sibling paired with the `is_active`
    the caller must write, newest first, instead of just the winner: the
    caller writes one Postgres row per entry, taking `is_active` from here
    rather than re-reading it from Attio -- that avoids relying on the PATCH
    below having already taken effect by the time it's read.
    """
    if not siblings:
        raise ValueError(f"no {list_slug} entries found for this org")
    siblings = sorted(siblings, key=lambda e: e.get("created_at") or "", reverse=True)
    org_id = v.parent_id(siblings[0])

    claimed: set[str | None] = set()
    reconciled: list[tuple[AttioRecord, bool]] = []
    for entry in siblings:
        key = vertical_key(list_slug, entry)
        reconciled.append((entry, key not in claimed))
        claimed.add(key)

    for entry, is_active in reconciled:
        if v.boolean(v.vals(entry), "is_active") is not is_active:
            _logger.info(
                "full resync: correcting %s is_active=%s for org %s entry %s",
                list_slug,
                is_active,
                org_id,
                v.entry_id(entry),
            )
            await patch_with_retry(
                client,
                f"/lists/{list_slug}/entries/{v.entry_id(entry)}",
                {"data": {"entry_values": {"is_active": is_active}}},
            )
    return reconciled


_BUYER_ROLE_UPSERT = text(
    """
    INSERT INTO buyer_roles(
        org_attio_id, model, mandate_status, ebitda_floor, check_size_min, check_size_max,
        ev_ceiling, deal_structure_tolerance, earnout_tolerance, profitable_only,
        investment_strategy, notes, key_contact_attio_id, acquisition_enrichment,
        deals_introduced, deals_converted, ebitda_ceiling, estimated_aum,
        notable_investments, key_personnel, relationship_warmth,
        target_region, target_country,
        last_mandate_briefing_date, prior_gcc_acquisition,
        target_vertical, target_stage, ticket_size,
        is_active, legacy_entry_id, raw_attio
    ) VALUES (
        :org_attio_id, :model, :mandate_status, CAST(:ebitda_floor AS jsonb),
        CAST(:check_size_min AS jsonb), CAST(:check_size_max AS jsonb),
        CAST(:ev_ceiling AS jsonb), :deal_structure_tolerance, :earnout_tolerance,
        :profitable_only, :investment_strategy, :notes,
        CASE WHEN EXISTS (SELECT 1 FROM person WHERE attio_id = :key_contact_attio_id)
             THEN :key_contact_attio_id ELSE NULL END,
        :acquisition_enrichment, :deals_introduced, :deals_converted,
        CAST(:ebitda_ceiling AS jsonb), CAST(:estimated_aum AS jsonb),
        :notable_investments, :key_personnel, :relationship_warmth,
        :target_region, :target_country,
        :last_mandate_briefing_date, :prior_gcc_acquisition,
        :target_vertical, :target_stage, :ticket_size,
        :is_active, :legacy_entry_id, CAST(:raw_attio AS jsonb)
    )
    ON CONFLICT (legacy_entry_id) DO UPDATE SET
        org_attio_id=excluded.org_attio_id,
        model=excluded.model, mandate_status=excluded.mandate_status,
        ebitda_floor=excluded.ebitda_floor, check_size_min=excluded.check_size_min,
        check_size_max=excluded.check_size_max, ev_ceiling=excluded.ev_ceiling,
        deal_structure_tolerance=excluded.deal_structure_tolerance,
        earnout_tolerance=excluded.earnout_tolerance, profitable_only=excluded.profitable_only,
        investment_strategy=excluded.investment_strategy, notes=excluded.notes,
        key_contact_attio_id=excluded.key_contact_attio_id,
        acquisition_enrichment=excluded.acquisition_enrichment,
        deals_introduced=excluded.deals_introduced, deals_converted=excluded.deals_converted,
        ebitda_ceiling=excluded.ebitda_ceiling, estimated_aum=excluded.estimated_aum,
        notable_investments=excluded.notable_investments,
        key_personnel=excluded.key_personnel, relationship_warmth=excluded.relationship_warmth,
        target_region=excluded.target_region, target_country=excluded.target_country,
        last_mandate_briefing_date=excluded.last_mandate_briefing_date,
        prior_gcc_acquisition=excluded.prior_gcc_acquisition,
        target_vertical=excluded.target_vertical,
        target_stage=excluded.target_stage, ticket_size=excluded.ticket_size,
        is_active=excluded.is_active,
        raw_attio=excluded.raw_attio, updated_at=now(), removed_at=NULL
    RETURNING id
    """
)


def _buyer_role_params(org_id: str, entry: AttioRecord, is_active: bool) -> BuyerRoleParams:
    values = v.vals(entry)
    return {
        "org_attio_id": org_id,
        "model": v.first(values, "model"),
        "mandate_status": v.first(values, "mandate_status"),
        "ebitda_floor": v.money(values, "ebitda_floor"),
        "check_size_min": v.money(values, "check_size_min"),
        "check_size_max": v.money(values, "check_size_max"),
        "ev_ceiling": v.money(values, "ev_ceiling"),
        "deal_structure_tolerance": v.first(values, "deal_structure_tolerance"),
        "earnout_tolerance": v.boolean(values, "earnout_tolerance"),
        "profitable_only": v.boolean(values, "profitable_only"),
        "investment_strategy": v.first(values, "investment_strategy"),
        "notes": v.first(values, "notes"),
        "key_contact_attio_id": v.ref(values, "key_contact"),
        "acquisition_enrichment": v.first(values, "acquisition_enrichment"),
        "deals_introduced": v.integer(values, "deals_introduced"),
        "deals_converted": v.integer(values, "deals_converted"),
        "ebitda_ceiling": v.money(values, "ebitda_ceiling"),
        "estimated_aum": v.money(values, "estimated_aum"),
        "notable_investments": v.first(values, "notable_investments"),
        "key_personnel": v.first(values, "key_personnel"),
        "relationship_warmth": v.first(values, "relationship_warmth"),
        # Attio multi-selects, stored as the selected option titles.
        "target_region": v.titles(values, "target_region"),
        "target_country": v.titles(values, "target_country"),
        "last_mandate_briefing_date": v.date(values, "last_mandate_briefing_date"),
        "prior_gcc_acquisition": v.first(values, "prior_gcc_acquisition"),
        # `target_vertical` is an Attio single-select; the rest are plain text.
        # `target_geography` and `geographic_focus` were both dropped here
        # 2026-09-26 -- target_region and target_country replace them.
        "target_vertical": v.first(values, "target_vertical"),
        "target_stage": v.first(values, "target_stage"),
        "ticket_size": v.first(values, "ticket_size"),
        "is_active": is_active,
        "legacy_entry_id": v.entry_id(entry),
        "raw_attio": entry,
    }


async def sync_buyer_role(client: AttioClientProtocol, entry_id: str, event: WebhookEvent) -> None:
    fetched = await get_with_retry(client, f"/lists/buyer_role/entries/{entry_id}")
    # Before `_fetch_siblings`, not after: `_reconcile_active_entry` PATCHes
    # `is_active` back to Attio, and a process must never write to the other
    # half of the shared workspace.
    if not in_scope(fetched["data"]):
        _logger.info("skipping out-of-scope buyer_role entry %s", entry_id)
        return
    org_id = v.parent_id(fetched["data"])
    # `is_active` is reconciled *within* a scope. An org can carry both a
    # real entry and a dev test one; reconciling them together would let the
    # newer test entry win and demote the production entry to
    # `is_active=False` in Attio -- corrupting the exact flag
    # `resolve_role_entry_id` and the matching engine read.
    siblings = [e for e in await _fetch_siblings(client, "buyer_role", org_id) if in_scope(e)]
    # Attio's list query can lag; without this the triggering entry is never upserted.
    if not any(v.entry_id(e) == entry_id for e in siblings):
        siblings.append(fetched["data"])
    reconciled = await _reconcile_active_entry(client, "buyer_role", siblings)
    async with get_sessionmaker()() as session:
        triggering_row_id = None
        mirror = await webhook_mirror(session, event)
        for entry, is_active in reconciled:
            params = _buyer_role_params(org_id, entry, is_active=is_active)
            result = await session.execute(_BUYER_ROLE_UPSERT, _for_text_sql("buyer_roles", params))
            row_id = result.scalar_one()
            await write_core(mirror, project_buyer_role(params))
            if v.entry_id(entry) == entry_id:
                triggering_row_id = row_id
        await _log_activity(
            session,
            event,
            SubjectType.BUYER_ROLE,
            object_slug="buyer_role",
            subject_attio_id=entry_id,
            subject_uuid=triggering_row_id,
        )
        await session.commit()


async def delete_buyer_role(entry_id: str, event: WebhookEvent) -> None:
    """Keyed on `legacy_entry_id`, which despite its name holds the entry's own
    live V2 `entry_id` (see `_buyer_role_params`) -- the same value the webhook
    reports. Not `id`, which is a local `gen_random_uuid()` no Attio id can
    match, and not `org_attio_id`, which stopped being unique in the 2026-08-28
    pluralization and would soft-delete every one of the org's entries.

    Deliberately does not reconcile `is_active` across the surviving siblings:
    that requires PATCHing Attio, and the entry this event is about is already
    gone. The nightly resync re-reconciles the org.
    """
    async with get_sessionmaker()() as session:
        removed_id = (
            await session.execute(
                text(
                    "UPDATE buyer_roles SET removed_at = now() "
                    "WHERE legacy_entry_id = :legacy_entry_id RETURNING id"
                ),
                {"legacy_entry_id": entry_id},
            )
        ).scalar_one_or_none()
        await (await webhook_mirror(session, event)).remove_buyer_role(entry_id)
        if removed_id is not None:
            await _log_activity(
                session,
                event,
                SubjectType.BUYER_ROLE,
                object_slug="buyer_role",
                subject_attio_id=entry_id,
                subject_uuid=removed_id,
            )
        await session.commit()


_SELLER_ROLE_UPSERT = text(
    """
    INSERT INTO seller_roles(
        org_attio_id, sector,
        outreach_tier, appetite_signal, relationship_status, est_revenue,
        est_ebitda, owner_salary, valuation_low, valuation_mid, valuation_high,
        sell_timeline, readiness_score, readiness_band,
        last_attempt_date, last_attempt_channel, last_attempt_outcome, lead_quality_score,
        re_engage_date, is_active,
        years_active, funding_stage, revenue_last_full_year, revenue_year_before,
        gross_margin_pct, ebitda_deducts_salary, annual_rent_cost,
        largest_customer_revenue_pct, repeat_revenue_pct, location_count,
        benchmark_score, benchmark_band, benchmark_quartile,
        pct_ebitda_margin, pct_revenue_growth, pct_revenue_per_employee,
        pct_concentration, pct_gross_margin, pct_premises_cost,
        pct_recurring_revenue, pct_capital_efficiency, pct_revenue_scale,
        implied_ev_low, implied_ev_high, ebitda_adjusted,
        headcount, days_to_get_paid, data_consent,
        lead_priority, routing_reason, quality_check, benchmark_review,
        include_in_benchmark, review_note, headline_flag, recommended_referral,
        legacy_entry_id, raw_attio
    ) VALUES (
        :org_attio_id, :sector,
        :outreach_tier, :appetite_signal, :relationship_status,
        CAST(:est_revenue AS jsonb), CAST(:est_ebitda AS jsonb), CAST(:owner_salary AS jsonb),
        CAST(:valuation_low AS jsonb), CAST(:valuation_mid AS jsonb),
        CAST(:valuation_high AS jsonb), :sell_timeline, :readiness_score, :readiness_band,
        :last_attempt_date, :last_attempt_channel, :last_attempt_outcome,
        :lead_quality_score, :re_engage_date, :is_active,
        :years_active, :funding_stage, CAST(:revenue_last_full_year AS jsonb),
        CAST(:revenue_year_before AS jsonb), :gross_margin_pct, :ebitda_deducts_salary,
        CAST(:annual_rent_cost AS jsonb), :largest_customer_revenue_pct, :repeat_revenue_pct,
        :location_count,
        :benchmark_score, :benchmark_band, :benchmark_quartile,
        :pct_ebitda_margin, :pct_revenue_growth, :pct_revenue_per_employee,
        :pct_concentration, :pct_gross_margin, :pct_premises_cost,
        :pct_recurring_revenue, :pct_capital_efficiency, :pct_revenue_scale,
        CAST(:implied_ev_low AS jsonb), CAST(:implied_ev_high AS jsonb),
        CAST(:ebitda_adjusted AS jsonb),
        :headcount, :days_to_get_paid, :data_consent,
        :lead_priority, :routing_reason, :quality_check, :benchmark_review,
        :include_in_benchmark, :review_note, :headline_flag, :recommended_referral,
        :legacy_entry_id,
        CAST(:raw_attio AS jsonb)
    )
    ON CONFLICT (legacy_entry_id) DO UPDATE SET
        org_attio_id=excluded.org_attio_id, sector=excluded.sector,
        outreach_tier=excluded.outreach_tier, appetite_signal=excluded.appetite_signal,
        relationship_status=excluded.relationship_status, est_revenue=excluded.est_revenue,
        est_ebitda=excluded.est_ebitda, owner_salary=excluded.owner_salary,
        valuation_low=excluded.valuation_low, valuation_mid=excluded.valuation_mid,
        valuation_high=excluded.valuation_high, sell_timeline=excluded.sell_timeline,
        readiness_score=excluded.readiness_score, readiness_band=excluded.readiness_band,
        last_attempt_date=excluded.last_attempt_date,
        last_attempt_channel=excluded.last_attempt_channel,
        last_attempt_outcome=excluded.last_attempt_outcome,
        lead_quality_score=excluded.lead_quality_score, re_engage_date=excluded.re_engage_date,
        is_active=excluded.is_active,
        years_active=excluded.years_active, funding_stage=excluded.funding_stage,
        revenue_last_full_year=excluded.revenue_last_full_year,
        revenue_year_before=excluded.revenue_year_before,
        gross_margin_pct=excluded.gross_margin_pct,
        ebitda_deducts_salary=excluded.ebitda_deducts_salary,
        annual_rent_cost=excluded.annual_rent_cost,
        largest_customer_revenue_pct=excluded.largest_customer_revenue_pct,
        repeat_revenue_pct=excluded.repeat_revenue_pct, location_count=excluded.location_count,
        benchmark_score=excluded.benchmark_score, benchmark_band=excluded.benchmark_band,
        benchmark_quartile=excluded.benchmark_quartile,
        pct_ebitda_margin=excluded.pct_ebitda_margin,
        pct_revenue_growth=excluded.pct_revenue_growth,
        pct_revenue_per_employee=excluded.pct_revenue_per_employee,
        pct_concentration=excluded.pct_concentration,
        pct_gross_margin=excluded.pct_gross_margin,
        pct_premises_cost=excluded.pct_premises_cost,
        pct_recurring_revenue=excluded.pct_recurring_revenue,
        pct_capital_efficiency=excluded.pct_capital_efficiency,
        pct_revenue_scale=excluded.pct_revenue_scale,
        implied_ev_low=excluded.implied_ev_low, implied_ev_high=excluded.implied_ev_high,
        ebitda_adjusted=excluded.ebitda_adjusted,
        headcount=excluded.headcount, days_to_get_paid=excluded.days_to_get_paid,
        data_consent=excluded.data_consent,
        lead_priority=excluded.lead_priority, routing_reason=excluded.routing_reason,
        quality_check=excluded.quality_check, benchmark_review=excluded.benchmark_review,
        include_in_benchmark=excluded.include_in_benchmark,
        review_note=excluded.review_note, headline_flag=excluded.headline_flag,
        recommended_referral=excluded.recommended_referral,
        raw_attio=excluded.raw_attio, updated_at=now(), removed_at=NULL
    RETURNING id
    """
)


def _seller_role_params(org_id: str, entry: AttioRecord, is_active: bool) -> SellerRoleParams:
    values = v.vals(entry)
    return {
        "org_attio_id": org_id,
        # Attio multiselect, mirroring `Organization.sector_focus` in shape and vocabulary.
        "sector": v.titles(values, "sector"),
        "outreach_tier": v.first(values, "outreach_tier"),
        "appetite_signal": v.first(values, "appetite_signal"),
        "relationship_status": v.first(values, "relationship_status"),
        "est_revenue": v.money(values, "est_revenue"),
        "est_ebitda": v.money(values, "est_ebitda"),
        "owner_salary": v.money(values, "owner_salary"),
        "valuation_low": v.money(values, "valuation_low"),
        "valuation_mid": v.money(values, "valuation_mid"),
        "valuation_high": v.money(values, "valuation_high"),
        "sell_timeline": v.first(values, "sell_timeline"),
        "readiness_score": v.number(values, "readiness_score"),
        "readiness_band": v.first(values, "readiness_band"),
        "last_attempt_date": v.date(values, "last_attempt_date"),
        "last_attempt_channel": v.first(values, "last_attempt_channel"),
        "last_attempt_outcome": v.first(values, "last_attempt_outcome"),
        "lead_quality_score": v.number(values, "lead_quality_score"),
        "re_engage_date": v.date(values, "re_engage_date"),
        "is_active": is_active,
        # Lead Magnet questionnaire fields (0fca196) -- same money shape as
        # est_revenue/est_ebitda/owner_salary above: {"amount", "currency"}
        # or NULL, never fabricated when absent.
        "years_active": v.integer(values, "years_active"),
        "funding_stage": v.first(values, "funding_stage"),
        "revenue_last_full_year": v.money(values, "revenue_last_full_year"),
        "revenue_year_before": v.money(values, "revenue_year_before"),
        "gross_margin_pct": v.number(values, "gross_margin_pct"),
        "ebitda_deducts_salary": v.boolean(values, "ebitda_deducts_salary"),
        "annual_rent_cost": v.money(values, "annual_rent_cost"),
        "largest_customer_revenue_pct": v.number(values, "largest_customer_revenue_pct"),
        "repeat_revenue_pct": v.number(values, "repeat_revenue_pct"),
        "location_count": v.integer(values, "location_count"),
        # Lead-magnet tool output (2026-09-06). Money fields are USD, matching
        # the currency attributes they mirror.
        "benchmark_score": v.number(values, "benchmark_score"),
        "benchmark_band": v.first(values, "benchmark_band"),
        "benchmark_quartile": v.first(values, "benchmark_quartile"),
        "pct_ebitda_margin": v.number(values, "pct_ebitda_margin"),
        "pct_revenue_growth": v.number(values, "pct_revenue_growth"),
        "pct_revenue_per_employee": v.number(values, "pct_revenue_per_employee"),
        "pct_concentration": v.number(values, "pct_concentration"),
        "pct_gross_margin": v.number(values, "pct_gross_margin"),
        "pct_premises_cost": v.number(values, "pct_premises_cost"),
        "pct_recurring_revenue": v.number(values, "pct_recurring_revenue"),
        "pct_capital_efficiency": v.number(values, "pct_capital_efficiency"),
        "pct_revenue_scale": v.number(values, "pct_revenue_scale"),
        "implied_ev_low": v.money(values, "implied_ev_low"),
        "implied_ev_high": v.money(values, "implied_ev_high"),
        "ebitda_adjusted": v.money(values, "ebitda_adjusted"),
        "headcount": v.integer(values, "headcount"),
        "days_to_get_paid": v.integer(values, "days_to_get_paid"),
        "data_consent": v.boolean(values, "data_consent"),
        "lead_priority": v.first(values, "lead_priority"),
        "routing_reason": v.first(values, "routing_reason"),
        "quality_check": v.first(values, "quality_check"),
        "benchmark_review": v.first(values, "benchmark_review"),
        "include_in_benchmark": v.boolean(values, "include_in_benchmark"),
        "review_note": v.first(values, "review_note"),
        "headline_flag": v.first(values, "headline_flag"),
        "recommended_referral": v.first(values, "recommended_referral"),
        "legacy_entry_id": v.entry_id(entry),
        "raw_attio": entry,
    }


async def sync_seller_role(client: AttioClientProtocol, entry_id: str, event: WebhookEvent) -> None:
    fetched = await get_with_retry(client, f"/lists/seller_role/entries/{entry_id}")
    # Before `_fetch_siblings`, not after: `_reconcile_active_entry` PATCHes
    # `is_active` back to Attio, and a process must never write to the other
    # half of the shared workspace.
    if not in_scope(fetched["data"]):
        _logger.info("skipping out-of-scope seller_role entry %s", entry_id)
        return
    org_id = v.parent_id(fetched["data"])
    # `is_active` is reconciled *within* a scope. An org can carry both a
    # real entry and a dev test one; reconciling them together would let the
    # newer test entry win and demote the production entry to
    # `is_active=False` in Attio -- corrupting the exact flag
    # `resolve_role_entry_id` and the matching engine read.
    siblings = [e for e in await _fetch_siblings(client, "seller_role", org_id) if in_scope(e)]
    # Attio's list query can lag; without this the triggering entry is never upserted.
    if not any(v.entry_id(e) == entry_id for e in siblings):
        siblings.append(fetched["data"])
    reconciled = await _reconcile_active_entry(client, "seller_role", siblings)
    async with get_sessionmaker()() as session:
        triggering_row_id = None
        mirror = await webhook_mirror(session, event)
        for entry, is_active in reconciled:
            params = _seller_role_params(org_id, entry, is_active=is_active)
            result = await session.execute(
                _SELLER_ROLE_UPSERT, _for_text_sql("seller_roles", params)
            )
            row_id = result.scalar_one()
            await write_core(mirror, project_seller_role(params))
            if v.entry_id(entry) == entry_id:
                triggering_row_id = row_id
        await _log_activity(
            session,
            event,
            SubjectType.SELLER_ROLE,
            object_slug="seller_role",
            subject_attio_id=entry_id,
            subject_uuid=triggering_row_id,
        )
        await session.commit()


async def delete_seller_role(entry_id: str, event: WebhookEvent) -> None:
    """Keyed on `legacy_entry_id` for the same reasons as `delete_buyer_role`
    -- see that docstring.
    """
    async with get_sessionmaker()() as session:
        removed_id = (
            await session.execute(
                text(
                    "UPDATE seller_roles SET removed_at = now() "
                    "WHERE legacy_entry_id = :legacy_entry_id RETURNING id"
                ),
                {"legacy_entry_id": entry_id},
            )
        ).scalar_one_or_none()
        await (await webhook_mirror(session, event)).remove_seller_role(entry_id)
        if removed_id is not None:
            await _log_activity(
                session,
                event,
                SubjectType.SELLER_ROLE,
                object_slug="seller_role",
                subject_attio_id=entry_id,
                subject_uuid=removed_id,
            )
        await session.commit()


# ---------------------------------------------------------------------------
# note — the unified notes object, api_slug "note" (a literal: one
# workspace, one object). `notes.id` reuses the Attio
# record's own id verbatim -- upserts are ON CONFLICT(id).
# `buyer_role_id`/`seller_role_id` are resolved here from the Attio record's
# SOURCE list entry_id via `legacy_entry_id`. No `raw_attio` column on this
# table, so it stays out of the generic batch machinery below --
# `full_resync.py` syncs it with a plain per-row loop instead.
# ---------------------------------------------------------------------------

_NOTE_UPSERT = text(
    """
    INSERT INTO notes(
        id, attio_id, organization_id, person_id, buyer_role_id, seller_role_id,
        note_type, primary_role, content, created_at
    ) VALUES (
        :id, :attio_id,
        CASE WHEN EXISTS (SELECT 1 FROM organizations WHERE attio_id = :organization_id)
             THEN :organization_id ELSE NULL END,
        CASE WHEN EXISTS (SELECT 1 FROM person WHERE attio_id = :person_id)
             THEN :person_id ELSE NULL END,
        (SELECT id FROM buyer_roles WHERE legacy_entry_id = :buyer_role_entry_id),
        (SELECT id FROM seller_roles WHERE legacy_entry_id = :seller_role_entry_id),
        :note_type, CAST(:primary_role AS meeting_role), :content,
        COALESCE(:created_at, now())
    )
    ON CONFLICT (id) DO UPDATE SET
        attio_id=excluded.attio_id,
        organization_id=excluded.organization_id, person_id=excluded.person_id,
        buyer_role_id=excluded.buyer_role_id, seller_role_id=excluded.seller_role_id,
        note_type=excluded.note_type, primary_role=excluded.primary_role,
        content=excluded.content,
        created_at=COALESCE(excluded.created_at, notes.created_at),
        removed_at=NULL
    """
)


def _note_params(data: AttioRecord) -> NoteParams:
    values = v.vals(data)
    record_id = v.record_id(data)
    return {
        "id": record_id,
        # Same value as `id` for a note that came from Attio, and the whole
        # point of the column: a note authored here whose Attio push failed
        # keeps a local gen_random_uuid() `id` and leaves this NULL, which is
        # what lets deletion reconciliation tell the two apart.
        "attio_id": record_id,
        "organization_id": v.ref(values, "organization_id"),
        "person_id": v.ref(values, "person_id"),
        "buyer_role_entry_id": v.first(values, "buyer_role_id"),
        "seller_role_entry_id": v.first(values, "seller_role_id"),
        "note_type": v.first(values, "note_type"),
        # Passed straight through: the Attio select's option titles are the
        # MeetingRole enum's own lowercase values, which are exactly the
        # meeting_role labels, so no mapping is needed on either side.
        "primary_role": v.first(values, "primary_role"),
        "content": v.first(values, "content"),
        # Slug is note_created_at, not created_at -- Attio reserves
        # created_at as a protected system attribute on every custom object.
        "created_at": v.timestamp(values, "note_created_at"),
        "raw_attio": data,
    }


async def sync_note(client: AttioClientProtocol, record_id: str, event: WebhookEvent) -> None:
    fetched = await get_with_retry(client, f"/objects/note/records/{record_id}")
    if not in_scope(fetched["data"]):
        _logger.info("skipping out-of-scope note %s", record_id)
        return
    params = _note_params(fetched["data"])
    async with get_sessionmaker()() as session:
        await session.execute(_NOTE_UPSERT, params)
        await write_core(await webhook_mirror(session, event), project_note(params))
        await _log_activity(
            session,
            event,
            SubjectType.NOTE,
            object_slug="note",
            subject_attio_id=params["id"],
        )
        await session.commit()


async def delete_note(record_id: str, event: WebhookEvent) -> None:
    """`notes.id` is the Attio record id verbatim (see `_NOTE_UPSERT`), so the
    webhook's record id addresses the row directly.

    Only ever reaches rows that originated in Attio. A note whose Attio push
    failed keeps a locally-minted `gen_random_uuid()` (`meetings`' publish
    path), which no Attio record id can match -- correctly leaving it alone,
    since Attio never held it.
    """
    async with get_sessionmaker()() as session:
        removed = (
            await session.execute(
                text("UPDATE notes SET removed_at = now() WHERE id = :id RETURNING id"),
                {"id": record_id},
            )
        ).scalar_one_or_none()
        await (await webhook_mirror(session, event)).remove_note(record_id)
        if removed is not None:
            await _log_activity(
                session,
                event,
                SubjectType.NOTE,
                object_slug="note",
                subject_attio_id=str(removed),
            )
        await session.commit()


# ---------------------------------------------------------------------------
# Batched writes for full_resync.py — multi-row `INSERT ... ON CONFLICT`
# instead of one commit per row, with a same-round-trip `RETURNING` for the
# content-consistency check, and a retry-then-per-row-fallback so one bad
# row can't sink an entire page.
# ---------------------------------------------------------------------------

# text()-SQL params need JSONB-typed values pre-serialized to strings (the
# statements above CAST(:x AS jsonb)); the ORM Core batch path below takes
# native dicts directly, since SQLAlchemy's JSONB type serializes them
# itself. `_organization_params`/etc. return native dicts so both paths can
# share one mapping function -- this converts for the text()-SQL callers.
_JSONB_FIELDS = {
    "organizations": ("funding_raised", "raw_attio"),
    "person": ("raw_attio",),
    "deals": ("value", "retainer_amount", "raw_attio"),
    "buyer_roles": (
        "ebitda_floor",
        "check_size_min",
        "check_size_max",
        "ev_ceiling",
        "ebitda_ceiling",
        "estimated_aum",
        "raw_attio",
    ),
    "seller_roles": (
        "est_revenue",
        "est_ebitda",
        "owner_salary",
        "valuation_low",
        "valuation_mid",
        "valuation_high",
        "revenue_last_full_year",
        "revenue_year_before",
        "annual_rent_cost",
        "implied_ev_low",
        "implied_ev_high",
        "ebitda_adjusted",
        "raw_attio",
    ),
}


def _for_text_sql(table_name: str, params: Mapping[str, Any]) -> JsonObject:
    jsonb_keys = _JSONB_FIELDS[table_name]
    return {k: (_j(val) if k in jsonb_keys else val) for k, val in params.items()}


_MODEL_TABLE: dict[SyncModel, str] = {
    Organization: "organizations",
    Person: "person",
    Deal: "deals",
    BuyerRole: "buyer_roles",
    SellerRole: "seller_roles",
}
_MODEL_UPSERT_SQL: dict[SyncModel, TextClause] = {
    Organization: _ORG_UPSERT,
    Person: _PERSON_UPSERT,
    Deal: _DEAL_UPSERT,
    BuyerRole: _BUYER_ROLE_UPSERT,
    SellerRole: _SELLER_ROLE_UPSERT,
}
_CONFLICT_COL: dict[SyncModel, str] = {
    Organization: "attio_id",
    Person: "attio_id",
    Deal: "attio_id",
    # legacy_entry_id, not org_attio_id: buyer_roles/seller_roles.org_attio_id
    # lost its UNIQUE constraint in the 2026-08-28 pluralization (Postgres
    # now mirrors every SOURCE Attio entry, one row each -- see BuyerRole's
    # docstring) -- org_attio_id is a plain indexed FK now, not a valid
    # ON CONFLICT target.
    BuyerRole: "legacy_entry_id",
    SellerRole: "legacy_entry_id",
}
# organizations.removed_at is Attio-owned (cleared whenever a currently-live
# record is (re)written -- see the raw-SQL upserts' `removed_at=NULL`) but
# isn't one of `_organization_params`' output keys, so the generic
# `excluded.<col>` derivation below would resolve it to NULL by accident
# (Postgres treats a column missing from a multi-row INSERT's value list as
# its default in `excluded`). Set it explicitly instead of relying on that.
_EXTRA_UPDATE_COLS = {
    Organization: {"removed_at": None},
    Person: {"removed_at": None},
    Deal: {"removed_at": None},
    BuyerRole: {"removed_at": None},
    SellerRole: {"removed_at": None},
}
# Never derive these from `excluded.<col>` -- `rows` never carries a value
# for any of them (they're all server-generated), so the generic derivation
# below would resolve every one of them to NULL on conflict. `updated_at`
# gets `now()` explicitly instead (matching every raw-SQL upsert above);
# `id` (BuyerRole/SellerRole's real primary key, separate from their
# `org_attio_id` conflict column) and `created_at` are just left alone.
_NEVER_UPDATE_COLS = {"id", "created_at", "updated_at"}


def _resolve_ref(value: str | None, valid_ids: set[str]) -> str | None:
    """Mirrors a `CASE WHEN EXISTS (...) THEN x ELSE NULL END` guard for the
    batch/ORM path, where a per-row correlated subquery isn't expressible
    inside one multi-row `VALUES` list — resolved instead against id sets
    already known this run, from earlier entity types' own bulk fetch
    (organizations/people/users all sync before deals/buyer_role/
    seller_role, per `full_resync.py`'s fixed entity-type order)."""
    return value if value in valid_ids else None


def _organization_batch_params(data: AttioRecord, user_ids: set[str]) -> OrganizationParams:
    params = cast(OrganizationParams, dict(_organization_params(data)))
    params["owner_attio_id"] = _resolve_ref(params["owner_attio_id"], user_ids)
    params["last_interaction_owner"] = _resolve_ref(params["last_interaction_owner"], user_ids)
    params["strongest_connection_user"] = _resolve_ref(
        params["strongest_connection_user"], user_ids
    )
    return params


def _person_batch_params(data: AttioRecord, org_ids: set[str], user_ids: set[str]) -> PersonParams:
    params = cast(PersonParams, dict(_person_params(data)))
    params["company_attio_id"] = _resolve_ref(params["company_attio_id"], org_ids)
    params["owner_attio_id"] = _resolve_ref(params["owner_attio_id"], user_ids)
    params["last_interaction_owner"] = _resolve_ref(params["last_interaction_owner"], user_ids)
    params["strongest_connection_user"] = _resolve_ref(
        params["strongest_connection_user"], user_ids
    )
    return params


def _deal_batch_params(
    data: AttioRecord, org_ids: set[str], person_ids: set[str], user_ids: set[str]
) -> DealParams:
    """Batch-path variant of `_deal_params`. `_deal_params` leaves
    `buyer_id`/`seller_id` ambiguous (could be an organization or a person)
    for the webhook path's `_DEAL_UPSERT`, which resolves each with a
    per-statement `CASE WHEN EXISTS` -- a multi-row `VALUES` list can't
    express that conditional per row generically, so the batch path
    resolves it here instead, using id sets already known this run."""
    params: dict[str, Any] = dict(_deal_params(data))
    buyer_id = params.pop("buyer_id")
    seller_id = params.pop("seller_id")
    params["buyer_organization_attio_id"] = _resolve_ref(buyer_id, org_ids)
    params["buyer_person_attio_id"] = _resolve_ref(buyer_id, person_ids)
    params["seller_organization_attio_id"] = _resolve_ref(seller_id, org_ids)
    params["owner_attio_id"] = _resolve_ref(params["owner_attio_id"], user_ids)
    params["last_interaction_owner"] = _resolve_ref(params["last_interaction_owner"], user_ids)
    return cast(DealParams, params)


def _buyer_role_batch_params(
    org_id: str, entry: AttioRecord, is_active: bool, person_ids: set[str]
) -> BuyerRoleParams:
    params = cast(BuyerRoleParams, dict(_buyer_role_params(org_id, entry, is_active)))
    params["key_contact_attio_id"] = _resolve_ref(params["key_contact_attio_id"], person_ids)
    return params


async def _upsert_batch(
    model: SyncModel,
    rows: list[JsonObject],
    cores: list[CoreRecord | None],
    batch: BatchMirror | None,
) -> dict[str, JsonObject]:
    """Batch-upserts `rows` for `model` in one round trip and returns
    `{conflict_key: raw_attio_as_written}`, built from the same statement's
    `RETURNING` clause -- for the caller's content-consistency check.
    Compare by key, never by list position: Postgres does not guarantee
    `RETURNING` preserves multi-row `VALUES` input order. The core mirror
    writes in the same transaction, so a batch lands in both schemas or neither.
    """
    if not rows:
        return {}
    conflict_col = _CONFLICT_COL[model]
    stmt = pg_insert(model).values(rows)
    # Restrict to columns the mapper populated -- a model column the mapper
    # doesn't map yet was never in the INSERT's VALUES, so blindly setting
    # `col=excluded.col` for it would wipe every existing row to NULL.
    mapped_cols = set(rows[0])
    update_cols = {
        c.name: getattr(stmt.excluded, c.name)
        for c in model.__table__.columns
        if c.name in mapped_cols and c.name != conflict_col and c.name not in _NEVER_UPDATE_COLS
    }
    update_cols["updated_at"] = func.now()
    update_cols.update(_EXTRA_UPDATE_COLS.get(model, {}))
    # Skip the write when content is unchanged, so a nightly resync doesn't
    # rewrite every row regardless of whether Attio's data moved. Still force
    # the write when `removed_at` is set, so a reappearing soft-deleted row
    # gets its `removed_at=NULL` reset even with byte-identical raw_attio.
    where = stmt.excluded.raw_attio.is_distinct_from(model.raw_attio)
    removed_at = getattr(model, "removed_at", None)
    if removed_at is not None:
        where = where | removed_at.is_not(None)
    stmt = stmt.on_conflict_do_update(index_elements=[conflict_col], set_=update_cols, where=where)
    conflict_column_obj = getattr(model, conflict_col)
    stmt = stmt.returning(conflict_column_obj, model.raw_attio)
    async with get_sessionmaker()() as session:
        result = await session.execute(stmt)
        returned = {row[0]: row[1] for row in result}
        mirror = mirror_for_batch(session, batch)
        for core in cores:
            if core is not None:
                await write_core(mirror, core)
        await session.commit()
        return returned


async def upsert_batch_with_retry(
    model: SyncModel,
    rows: list[JsonObject],
    page_label: str = "",
    *,
    cores: list[CoreRecord] | None = None,
    batch: BatchMirror | None = None,
) -> tuple[int, int, dict[str, JsonObject]]:
    """Batches `rows` for `model`; on a transient DB error, retries the
    whole batch with backoff; on any other error (e.g. one malformed row),
    falls back to the existing single-row `text()` upsert one row at a time
    so a single bad row is reported and skipped instead of losing the whole
    page. Returns `(ok, failed, returned_by_key)` -- the last only populated
    on the batch-success path, for the content-consistency check. `page_label`
    is purely for tracing (e.g. "page 2/7") when a caller writes several
    pages of the same table concurrently -- optional, defaults to blank.
    """
    conflict_col = _CONFLICT_COL[model]
    table_name = _MODEL_TABLE[model]
    core_rows: list[CoreRecord | None] = list(cores) if cores is not None else [None] * len(rows)

    def _log_retry(attempt: int, exc: Exception, delay: float) -> None:
        _logger.warning(
            "full resync: %s %s batch upsert attempt %d failed (transient), retrying in %ds",
            table_name,
            page_label,
            attempt,
            delay,
            exc_info=exc,
        )

    try:
        returned = await retry_with_backoff(
            lambda: _upsert_batch(model, rows, core_rows, batch),
            is_retryable=lambda exc: isinstance(exc, OperationalError),
            max_attempts=3,
            delay_seconds=lambda attempt: min(30, 5 * attempt),
            on_retry=_log_retry,
        )
        return len(rows), 0, returned
    except Exception:
        pass  # not transient (e.g. a bad row), or retries exhausted -- fall back to per-row

    _logger.warning(
        "full resync: batch upsert failed for %s %s (%d rows), falling back to per-row",
        table_name,
        page_label,
        len(rows),
    )
    ok = failed = 0
    single_stmt = _MODEL_UPSERT_SQL[model]
    async with get_sessionmaker()() as session:
        for row, core in zip(rows, core_rows, strict=True):
            try:
                await session.execute(single_stmt, _for_text_sql(table_name, row))
                if core is not None:
                    await write_core(mirror_for_batch(session, batch), core)
                await session.commit()
                ok += 1
            except Exception:
                await session.rollback()
                failed += 1
                _logger.error(
                    "full resync: failed to upsert row %r", row.get(conflict_col), exc_info=True
                )
    return ok, failed, {}


class AttioSyncRepository:
    """Implements `application.ports.attio_sync.AttioSyncRepositoryPort` by
    delegating to this module's own free functions — kept as thin methods
    here rather than turning the free functions themselves into methods, so
    `full_resync.py`'s direct calls to the free functions (its own bulk
    page-through, not per-record dispatch) are unaffected.
    """

    async def sync_organization(
        self, client: AttioClientProtocol, record_id: str, event: WebhookEvent
    ) -> None:
        await sync_organization(client, record_id, event)

    async def sync_person(
        self, client: AttioClientProtocol, record_id: str, event: WebhookEvent
    ) -> None:
        await sync_person(client, record_id, event)

    async def sync_deal(
        self, client: AttioClientProtocol, record_id: str, event: WebhookEvent
    ) -> None:
        await sync_deal(client, record_id, event)

    async def sync_note(
        self, client: AttioClientProtocol, record_id: str, event: WebhookEvent
    ) -> None:
        await sync_note(client, record_id, event)

    async def sync_buyer_role(
        self, client: AttioClientProtocol, entry_id: str, event: WebhookEvent
    ) -> None:
        await sync_buyer_role(client, entry_id, event)

    async def sync_seller_role(
        self, client: AttioClientProtocol, entry_id: str, event: WebhookEvent
    ) -> None:
        await sync_seller_role(client, entry_id, event)

    async def delete_organization(self, record_id: str, event: WebhookEvent) -> None:
        await delete_organization(record_id, event)

    async def delete_person(self, record_id: str, event: WebhookEvent) -> None:
        await delete_person(record_id, event)

    async def delete_deal(self, record_id: str, event: WebhookEvent) -> None:
        await delete_deal(record_id, event)

    async def delete_note(self, record_id: str, event: WebhookEvent) -> None:
        await delete_note(record_id, event)

    async def delete_buyer_role(self, entry_id: str, event: WebhookEvent) -> None:
        await delete_buyer_role(entry_id, event)

    async def delete_seller_role(self, entry_id: str, event: WebhookEvent) -> None:
        await delete_seller_role(entry_id, event)
