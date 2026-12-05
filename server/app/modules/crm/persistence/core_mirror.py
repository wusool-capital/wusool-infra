"""Writes the `core` schema beside the public tables, with raw SQL.

The core tables have no ORM models. Each row runs in its own savepoint, so a
row the schema refuses is skipped and counted while the caller's transaction
still commits. An update is guarded by a diff, so an unchanged row touches
nothing. The event is recorded before any update, because the capture trigger
refuses an update without one.
"""

import functools
import logging
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import cast
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.crm.application.ports.core_mirror import CoreMirrorPort
from app.modules.crm.config import get_settings
from app.modules.crm.domain.core_records import (
    CONSTRAINT_VIOLATION,
    DATABASE_ERROR,
    INVALID_VALUE,
    OPTION_MAP_MISSING,
    OWNER_MISSING,
    CoreBuyerRole,
    CoreInteractionStats,
    CoreMandate,
    CoreMandateStats,
    CoreMeeting,
    CoreNote,
    CoreOrganization,
    CorePairDeal,
    CorePerson,
    CoreSellerRole,
    CoreUser,
    MirrorEntity,
    MirrorEvent,
    MirrorOutcome,
    MirrorTally,
    SkipReason,
    counterparty_status,
    parent_missing,
    ref_missing,
)
from app.modules.crm.persistence.core_links import (
    BUYER_ROLE_GEOGRAPHIES,
    BUYER_TARGET_SECTOR,
    ORGANIZATION_CATEGORIES,
    ORGANIZATION_GEOGRAPHIC_FOCUS,
    ORGANIZATION_SECTOR_FOCUS,
    ORGANIZATION_STAGE_FOCUS,
    ORGANIZATION_TYPE,
    PERSON_ROLES,
    SELLER_ROLE_SECTORS,
    LinkPlan,
    LinkTitles,
    apply_links,
    plan_links,
    resolve_codes,
)
from app.modules.crm.persistence.core_stats import StatsPlan, StatsWrite, apply_stats, plan_stats
from app.modules.events import EventInput, EventLinks, SqlAlchemyEventRecorder

_logger = logging.getLogger("app.modules.crm.core_mirror")
# Column types are fixed by migration, so one lookup per table lasts the process.
_SCALED_NUMERICS: dict[str, dict[str, str]] = {}

type BindValue = str | int | bool | Decimal | date | datetime | UUID | list[str] | None
type Columns = tuple[tuple[str, str], ...]
"""(column, SQL expression) pairs. An expression is a `:bind` or a scalar subselect."""

_ORG_ID = (
    "(SELECT o.id FROM core.organizations o WHERE o.attio_record_id = :company_attio_id LIMIT 1)"
)
_PERSON_ID = (
    "(SELECT p.id FROM core.people p WHERE p.attio_record_id = :key_contact_attio_id LIMIT 1)"
)
_ORG_OWNER = (
    "(SELECT u.id FROM core.users u WHERE u.attio_workspace_member_id = :owner_attio_id LIMIT 1)"
)
_COUNTRY = "(SELECT c.code FROM ref.countries c WHERE c.attio_option_title = :hq_country LIMIT 1)"
_REGION = "(SELECT r.code FROM ref.regions r WHERE r.attio_option_title = :region LIMIT 1)"
_BUYER_ROLE_ID = (
    "(SELECT br.id FROM core.buyer_roles br WHERE br.attio_entry_id = :buyer_role_entry_id LIMIT 1)"
)
_SELLER_ROLE_ID = (
    "(SELECT sr.id FROM core.seller_roles sr "
    "WHERE sr.attio_entry_id = :seller_role_entry_id LIMIT 1)"
)

_STAGE_CODE = (
    "SELECT COALESCE("
    "(SELECT m.stage_code FROM ref.attio_stage_map m "
    "JOIN ref.mandate_stages s ON s.code = m.stage_code "
    "WHERE m.attio_stage_title = :stage_title AND m.stage_code IS NOT NULL LIMIT 1), "
    # A status-only title (On Hold, Passed, Lost, Failed) keeps the deal's last real stage.
    "(SELECT COALESCE("
    "(SELECT c.stage_code FROM core.mandates c WHERE c.attio_record_id = :record_id), "
    "(SELECT m.stage_code FROM public.deal_stage_events e "
    "JOIN ref.attio_stage_map m ON m.attio_stage_title = e.to_stage AND m.stage_code IS NOT NULL "
    "JOIN ref.mandate_stages s ON s.code = m.stage_code "
    "WHERE e.deal_attio_id = :record_id ORDER BY e.ts DESC LIMIT 1), "
    "'lead') "
    "WHERE EXISTS (SELECT 1 FROM ref.attio_stage_map m WHERE m.attio_stage_title = :stage_title "
    "AND m.stage_code IS NULL AND m.status_code IS NOT NULL)))"
)
# A status-only stage title sets the status; otherwise the Attio deal status does,
# or `active` when that is absent (ref.attio_stage_map DDL).
_STATUS_CODE = (
    "SELECT COALESCE("
    "(SELECT m.status_code FROM ref.attio_stage_map m "
    "JOIN ref.mandate_statuses t ON t.code = m.status_code "
    "WHERE m.attio_stage_title = :stage_title AND m.stage_code IS NULL "
    "AND m.status_code IS NOT NULL LIMIT 1), "
    "(SELECT m.status_code FROM ref.attio_stage_map m "
    "JOIN ref.mandate_statuses t ON t.code = m.status_code "
    "WHERE m.attio_stage_title = :status_title AND m.status_code IS NOT NULL LIMIT 1), "
    "(SELECT t.code FROM ref.mandate_statuses t WHERE t.code = 'active'))"
)


@dataclass(frozen=True, kw_only=True)
class _Children:
    """Child rows written with their parent row, under the same event."""

    differs: Callable[[UUID], Awaitable[bool]]
    apply: Callable[[UUID, UUID], Awaitable[None]]


# What the public mirror methods take: one record, or an Attio id plus a name or score.
type _MirrorArg = (
    CoreUser
    | CoreOrganization
    | CorePerson
    | CoreBuyerRole
    | CoreSellerRole
    | CoreMandate
    | CoreNote
    | CoreMeeting
    | Decimal
    | str
)


def _contained[M: Callable[..., Coroutine[None, None, MirrorOutcome]]](
    entity: MirrorEntity,
) -> Callable[[M], M]:
    """Run one mirror call in its own savepoint, so no core failure can abort the public write.

    `_guarded` only covers the row write; lookups and legacy-id fixes run before it.
    """

    def wrap(method: M) -> M:
        name = getattr(method, "__name__", "mirror call")

        @functools.wraps(method)
        async def run(
            self: "SqlAlchemyCoreMirror", *args: _MirrorArg, **kwargs: _MirrorArg
        ) -> MirrorOutcome:
            try:
                async with self._session.begin_nested():
                    return await method(self, *args, **kwargs)
            except DBAPIError as exc:
                _logger.warning(
                    "core mirror skipped %s in %s: %s sqlstate %s",
                    entity,
                    name,
                    type(exc.orig).__name__,
                    getattr(exc.orig, "sqlstate", None),
                )
                return self._skip(entity, DATABASE_ERROR)

        return cast(M, run)

    return wrap


@dataclass(frozen=True, kw_only=True)
class _BuySidePlan:
    """The buy-side mandate a buyer's first `/find-match` pairing opens."""

    code_name: str
    name: str
    stage_code: str
    buyer_role_id: UUID
    owner_id: UUID


class SqlAlchemyCoreMirror:
    """Each written row records its own event, keyed on the operation's key plus the
    row, so a rerun of the same webhook delivery or resync batch reuses it.
    """

    def __init__(
        self, session: AsyncSession, event: MirrorEvent, *, tally: MirrorTally | None = None
    ) -> None:
        self._session = session
        self._event = event
        self._key = event.idempotency_key or str(uuid4())
        self._tally = tally or MirrorTally()

    @property
    def tally(self) -> MirrorTally:
        return self._tally

    # -- skip bookkeeping -------------------------------------------------

    def _skip(self, entity: MirrorEntity, reason: SkipReason) -> MirrorOutcome:
        self._tally.record(entity, MirrorOutcome.SKIPPED, reason)
        return MirrorOutcome.SKIPPED

    async def _guarded(
        self,
        entity: MirrorEntity,
        key: str,
        write: Callable[[], Awaitable[MirrorOutcome]],
    ) -> MirrorOutcome:
        try:
            async with self._session.begin_nested():
                outcome = await write()
        except (IntegrityError, DataError) as exc:
            _logger.warning(
                "core mirror skipped %s %s: sqlstate %s",
                entity,
                key,
                getattr(exc.orig, "sqlstate", None),
            )
            return self._skip(entity, CONSTRAINT_VIOLATION)
        self._tally.record(entity, outcome)
        return outcome

    # -- row primitives ---------------------------------------------------

    async def _record(
        self, entity: MirrorEntity, action: str, links: EventLinks, row_id: UUID
    ) -> UUID:
        return await SqlAlchemyEventRecorder(self._session).record(
            EventInput(
                event_type=f"{entity}.{action}",
                actor_kind=self._event.actor_kind,
                actor_user_id=self._event.actor_user_id,
                source=self._event.source,
                summary=f"{entity.replace('_', ' ').capitalize()} {action}",
                links=links,
                idempotency_key=f"{self._key}:{entity}:{row_id}",
                raw_input_id=self._event.raw_input_id,
            )
        )

    async def _write_row(
        self,
        *,
        entity: MirrorEntity,
        table: str,
        find_where: str,
        params: dict[str, BindValue],
        columns: Columns,
        links_for: Callable[[UUID], EventLinks],
        schema: str = "core",
        synced_at: bool = False,
        children: _Children | None = None,
        links: tuple[LinkTitles, ...] = (),
        ensure_only: bool = False,
        stats: StatsWrite | None = None,
    ) -> MirrorOutcome:
        qualified = f"{schema}.{table}"
        insert_cols = columns + ((("attio_synced_at", "now()"),) if synced_at else ())
        found = await self._find(qualified, find_where, params)

        if found is None:
            row_id, created = await self._insert_or_find(qualified, insert_cols, find_where, params)
            if created:
                plans = await self._link_plans(entity, links, row_id)
                stats_plan = await self._stats_plan(stats, row_id)
                event_id = await self._record(entity, "synced", links_for(row_id), row_id)
                if children is not None:
                    await children.apply(row_id, event_id)
                await apply_links(self._session, plans, event_id=event_id)
                await self._apply_stats(stats_plan, event_id)
                return MirrorOutcome.WRITTEN
            found = row_id
        if ensure_only:
            return MirrorOutcome.UNCHANGED

        scaled = await self._scaled_numerics(qualified)
        # Compare as stored: numeric(5,2) keeps 33.33 of 33.333, so a raw compare never settles.
        diff = " OR ".join(
            f"{n} IS DISTINCT FROM CAST({e} AS {scaled[n]})"
            if n in scaled
            else f"{n} IS DISTINCT FROM {e}"
            for n, e in columns
        )
        row_changed = (
            await self._session.execute(
                text(f"SELECT EXISTS (SELECT 1 FROM {qualified} WHERE id = :_id AND ({diff}))"),
                {**params, "_id": found},
            )
        ).scalar_one()
        children_changed = children is not None and await children.differs(found)
        plans = await self._link_plans(entity, links, found)
        links_changed = any(plan.changed for plan in plans)
        stats_plan = await self._stats_plan(stats, found)
        stats_changed = stats_plan is not None and stats_plan.changed
        if not row_changed and not children_changed and not links_changed and not stats_changed:
            return MirrorOutcome.UNCHANGED

        event_id = await self._record(entity, "synced", links_for(found), found)
        if row_changed:
            sets = [f"{n} = {e}" for n, e in columns]
            if synced_at:
                sets.append("attio_synced_at = now()")
            await self._session.execute(
                text(f"UPDATE {qualified} SET {', '.join(sets)} WHERE id = :_id"),
                {**params, "_id": found},
            )
        if children is not None and children_changed:
            await children.apply(found, event_id)
        await apply_links(self._session, plans, event_id=event_id)
        await self._apply_stats(stats_plan, event_id)
        return MirrorOutcome.WRITTEN

    async def _scaled_numerics(self, qualified: str) -> dict[str, str]:
        """Each numeric column with a declared scale, and its type, e.g. `numeric(5,2)`."""
        cached = _SCALED_NUMERICS.get(qualified)
        if cached is None:
            rows = await self._session.execute(
                text(
                    "SELECT attname, format_type(atttypid, atttypmod) FROM pg_attribute "
                    "WHERE attrelid = CAST(:t AS regclass) AND atttypid = 'numeric'::regtype "
                    "AND atttypmod > 0 AND NOT attisdropped"
                ),
                {"t": qualified},
            )
            cached = {str(name): str(kind) for name, kind in rows}
            _SCALED_NUMERICS[qualified] = cached
        return cached

    async def _stats_plan(self, stats: StatsWrite | None, parent_id: UUID) -> StatsPlan | None:
        if stats is None:
            return None
        return await plan_stats(self._session, stats, parent_id)

    async def _apply_stats(self, plan: StatsPlan | None, event_id: UUID) -> None:
        if plan is not None:
            await apply_stats(self._session, plan, event_id=event_id)

    async def _user_id(self, attio_member_id: str | None) -> UUID | None:
        """Null for an unknown member; the stats row still writes without its actor."""
        return await self._lookup_optional(
            "SELECT id FROM core.users WHERE attio_workspace_member_id = :key LIMIT 1",
            attio_member_id,
        )

    async def _interaction_write(
        self, *, table: str, key: str, stats: CoreInteractionStats | None
    ) -> StatsWrite | None:
        if stats is None:
            return None
        return StatsWrite(
            table=table,
            key=key,
            columns={
                "first_interaction_at": stats.first_interaction_at,
                "last_interaction_at": stats.last_interaction_at,
                "next_interaction_at": stats.next_interaction_at,
                "first_email_at": stats.first_email_at,
                "last_email_at": stats.last_email_at,
                "first_calendar_at": stats.first_calendar_at,
                "last_calendar_at": stats.last_calendar_at,
                "next_calendar_at": stats.next_calendar_at,
                "last_channel": stats.last_channel,
                "last_subject": stats.last_subject,
                "last_owner_user_id": await self._user_id(stats.last_owner_attio_id),
                "strongest_connection_user_id": await self._user_id(
                    stats.strongest_connection_attio_id
                ),
            },
        )

    async def _mandate_stats_write(self, stats: CoreMandateStats | None) -> StatsWrite | None:
        if stats is None:
            return None
        return StatsWrite(
            table="core.mandate_interaction_stats",
            key="mandate_id",
            columns={
                "last_interaction_at": stats.last_interaction_at,
                "next_interaction_at": stats.next_interaction_at,
                "last_subject": stats.last_subject,
                "last_owner_user_id": await self._user_id(stats.last_owner_attio_id),
                "connection_strength": stats.connection_strength,
            },
        )

    async def _link_plans(
        self, entity: MirrorEntity, links: tuple[LinkTitles, ...], parent_id: UUID
    ) -> tuple[LinkPlan, ...]:
        """Each unresolved title is counted as a skip; the parent row is not skipped."""
        plans = await plan_links(self._session, links, parent_id)
        for plan in plans:
            for _ in range(plan.unresolved):
                self._skip(entity, OPTION_MAP_MISSING)
        return plans

    async def _insert_or_find(
        self,
        qualified: str,
        insert_cols: Columns,
        find_where: str,
        params: dict[str, BindValue],
    ) -> tuple[UUID, bool]:
        """The new row's id, or the id of the row a concurrent delivery inserted first."""
        insert = (
            f"INSERT INTO {qualified} ({', '.join(n for n, _ in insert_cols)}) "
            f"VALUES ({', '.join(e for _, e in insert_cols)})"
        )
        new_id = (
            await self._session.execute(
                text(f"{insert} ON CONFLICT DO NOTHING RETURNING id"), params
            )
        ).scalar_one_or_none()
        if new_id is not None:
            return new_id, True
        existing = await self._find(qualified, find_where, params)
        if existing is not None:
            return existing, False
        # Another unique column conflicted; inserting again raises it for `_guarded`.
        retried = (await self._session.execute(text(f"{insert} RETURNING id"), params)).scalar_one()
        return retried, True

    async def _find(
        self, qualified: str, find_where: str, params: dict[str, BindValue]
    ) -> UUID | None:
        return (
            await self._session.execute(
                text(f"SELECT id FROM {qualified} WHERE {find_where} LIMIT 1"), params
            )
        ).scalar_one_or_none()

    async def _remove_row(
        self,
        *,
        entity: MirrorEntity,
        table: str,
        find_where: str,
        params: dict[str, BindValue],
        links_for: Callable[[UUID], EventLinks],
    ) -> MirrorOutcome:
        found = (
            await self._session.execute(
                text(f"SELECT id, removed_at FROM core.{table} WHERE {find_where} LIMIT 1"),
                params,
            )
        ).one_or_none()
        if found is None or found.removed_at is not None:
            return MirrorOutcome.UNCHANGED
        await self._record(entity, "removed", links_for(found.id), found.id)
        await self._session.execute(
            text(f"UPDATE core.{table} SET removed_at = now() WHERE id = :_id"),
            {"_id": found.id},
        )
        return MirrorOutcome.WRITTEN

    async def _lookup(self, sql: str, params: dict[str, BindValue]) -> UUID | None:
        return (await self._session.execute(text(sql), params)).scalar_one_or_none()

    async def _free_legacy_id(
        self, params: dict[str, BindValue], *, table: str, column: str, key_column: str
    ) -> None:
        """Drop a legacy id another row already holds, so only that column waits, not the row."""
        value = params.get(column)
        if value is None:
            return
        taken = await self._session.execute(
            text(
                f"SELECT 1 FROM core.{table} WHERE {column} = :value "
                f"AND {key_column} IS DISTINCT FROM :key LIMIT 1"
            ),
            {"value": value, "key": params[key_column]},
        )
        if taken.first() is not None:
            _logger.warning(
                "core mirror: %s.%s %s is held by another row; written as NULL",
                table,
                column,
                value,
            )
            params[column] = None

    # -- children ---------------------------------------------------------

    async def _claimed_elsewhere(
        self, table: str, column: str, owner_column: str, owner: UUID, values: list[str]
    ) -> set[str]:
        """Values another row already owns, which this row cannot take."""
        if not values:
            return set()
        rows = await self._session.execute(
            text(
                f"SELECT {column}::text FROM core.{table} "
                f"WHERE {column} = ANY(CAST(:values AS text[])) AND {owner_column} <> :owner"
            ),
            {"values": values, "owner": owner},
        )
        return {row[0] for row in rows}

    async def _child_list(
        self, table: str, column: str, parent_column: str, parent_id: UUID
    ) -> list[str]:
        """A parent's child values, primary first, as the change record shows them."""
        rows = await self._session.execute(
            text(
                f"SELECT {column}::text FROM core.{table} "  # noqa: S608
                f"WHERE {parent_column} = :parent ORDER BY is_primary DESC, {column}"
            ),
            {"parent": parent_id},
        )
        return [str(r[0]) for r in rows]

    async def _record_list_change(
        self,
        event_id: UUID,
        table_name: str,
        record_id: UUID,
        field_code: str,
        before: list[str],
        after: list[str],
    ) -> None:
        # Child rows have no trigger (go-live plan DDL), so the parent records the change.
        before, after = before[:1] + sorted(before[1:]), after[:1] + sorted(after[1:])
        if before == after:
            return
        await self._session.execute(
            text(
                "INSERT INTO audit.record_changes "
                "(event_id, table_name, record_id, field_code, old_value, new_value) "
                "VALUES (:event_id, :table_name, :record_id, :field_code, :old, :new) "
                "ON CONFLICT DO NOTHING"
            ),
            {
                "event_id": event_id,
                "table_name": table_name,
                "record_id": record_id,
                "field_code": field_code,
                "old": ",".join(before),
                "new": ",".join(after),
            },
        )

    def _domain_children(self, domains: tuple[str, ...]) -> _Children:
        async def wanted(org_id: UUID) -> list[str]:
            claimed = await self._claimed_elsewhere(
                "organization_domains", "domain", "organization_id", org_id, list(domains)
            )
            return [d for d in domains if d not in claimed]

        async def differs(org_id: UUID) -> bool:
            current = (
                await self._session.execute(
                    text(
                        "SELECT domain::text, is_primary FROM core.organization_domains "
                        "WHERE organization_id = :org_id"
                    ),
                    {"org_id": org_id},
                )
            ).all()
            desired = {(d, i == 0) for i, d in enumerate(await wanted(org_id))}
            return {(row[0], row[1]) for row in current} != desired

        async def apply(org_id: UUID, event_id: UUID) -> None:
            domains_now = await wanted(org_id)
            before = await self._child_list(
                "organization_domains", "domain", "organization_id", org_id
            )
            await self._session.execute(
                text(
                    "DELETE FROM core.organization_domains WHERE organization_id = :org_id "
                    "AND domain::text <> ALL(CAST(:domains AS text[]))"
                ),
                {"org_id": org_id, "domains": domains_now},
            )
            # Clear first: the partial unique index allows one primary per organization.
            await self._session.execute(
                text(
                    "UPDATE core.organization_domains SET is_primary = false "
                    "WHERE organization_id = :org_id AND is_primary"
                ),
                {"org_id": org_id},
            )
            for index, domain in enumerate(domains_now):
                await self._session.execute(
                    text(
                        "INSERT INTO core.organization_domains AS od "
                        "(organization_id, domain, is_primary) "
                        "VALUES (:org_id, :domain, :is_primary) "
                        "ON CONFLICT (domain) DO UPDATE SET "
                        "is_primary = excluded.is_primary, updated_at = now() "
                        "WHERE od.organization_id = excluded.organization_id"
                    ),
                    {"org_id": org_id, "domain": domain, "is_primary": index == 0},
                )
            await self._record_list_change(
                event_id, "core.organizations", org_id, "domains", before, domains_now
            )

        return _Children(differs=differs, apply=apply)

    def _email_children(self, emails: tuple[str, ...]) -> _Children:
        async def wanted(person_id: UUID) -> list[str]:
            claimed = await self._claimed_elsewhere(
                "person_emails", "email", "person_id", person_id, list(emails)
            )
            return [e for e in emails if e not in claimed]

        async def differs(person_id: UUID) -> bool:
            current = (
                await self._session.execute(
                    text(
                        "SELECT email::text, is_primary FROM core.person_emails "
                        "WHERE person_id = :person_id"
                    ),
                    {"person_id": person_id},
                )
            ).all()
            desired = {(e, i == 0) for i, e in enumerate(await wanted(person_id))}
            return {(row[0], row[1]) for row in current} != desired

        async def apply(person_id: UUID, event_id: UUID) -> None:
            emails_now = await wanted(person_id)
            before = await self._child_list("person_emails", "email", "person_id", person_id)
            await self._session.execute(
                text(
                    "DELETE FROM core.person_emails WHERE person_id = :person_id "
                    "AND email::text <> ALL(CAST(:emails AS text[]))"
                ),
                {"person_id": person_id, "emails": emails_now},
            )
            await self._session.execute(
                text(
                    "UPDATE core.person_emails SET is_primary = false "
                    "WHERE person_id = :person_id AND is_primary"
                ),
                {"person_id": person_id},
            )
            for index, email in enumerate(emails_now):
                await self._session.execute(
                    text(
                        "INSERT INTO core.person_emails AS pe "
                        "(person_id, email, is_primary, source) "
                        "VALUES (:person_id, :email, :is_primary, 'attio') "
                        "ON CONFLICT (email) DO UPDATE SET "
                        "is_primary = excluded.is_primary, updated_at = now() "
                        "WHERE pe.person_id = excluded.person_id"
                    ),
                    {"person_id": person_id, "email": email, "is_primary": index == 0},
                )
            await self._record_list_change(
                event_id, "core.people", person_id, "emails", before, emails_now
            )

        return _Children(differs=differs, apply=apply)

    # -- users ------------------------------------------------------------

    @_contained(MirrorEntity.USER)
    async def upsert_user(self, user: CoreUser) -> MirrorOutcome:
        entity = MirrorEntity.USER
        if user.email is None:
            return self._skip(entity, INVALID_VALUE)
        params: dict[str, BindValue] = {
            "attio_workspace_member_id": user.attio_workspace_member_id,
            "email": user.email,
            "full_name": user.full_name,
            "is_active": user.is_active,
        }
        columns: Columns = (
            ("attio_workspace_member_id", ":attio_workspace_member_id"),
            ("email", ":email"),
            ("full_name", ":full_name"),
            ("is_active", ":is_active"),
        )
        return await self._guarded(
            entity,
            user.attio_workspace_member_id,
            lambda: self._write_row(
                entity=entity,
                table="users",
                find_where="attio_workspace_member_id = :attio_workspace_member_id",
                params=params,
                columns=columns,
                links_for=lambda _id: EventLinks(),
            ),
        )

    # -- organizations ----------------------------------------------------

    def _organization_columns(self) -> Columns:
        return (
            ("attio_record_id", ":attio_record_id"),
            ("name", ":name"),
            ("description", ":description"),
            ("hq_country", _COUNTRY),
            ("region_code", _REGION),
            ("owner_user_id", _ORG_OWNER),
            ("relationship_status", ":relationship_status"),
            ("connection_strength", ":connection_strength"),
            ("employee_range", ":employee_range"),
            ("estimated_arr", ":estimated_arr"),
            ("lead_source", ":lead_source"),
            ("funding_raised_usd", ":funding_raised_usd"),
            ("founded_on", ":founded_on"),
            ("ticket_size_text", ":ticket_size_text"),
            ("client_type_text", ":client_type_text"),
            ("logo_url", ":logo_url"),
            ("linkedin_url", ":linkedin_url"),
            ("angellist_url", ":angellist_url"),
            ("facebook_url", ":facebook_url"),
            ("instagram_url", ":instagram_url"),
            ("twitter_url", ":twitter_url"),
            ("twitter_follower_count", ":twitter_follower_count"),
            ("source_place_id", ":source_place_id"),
            ("is_active", ":is_active"),
            ("avatar_url", ":avatar_url"),
            ("legacy_attio_id", ":legacy_attio_id"),
            ("removed_at", "NULL"),
        )

    @_contained(MirrorEntity.ORGANIZATION)
    async def upsert_organization(self, organization: CoreOrganization) -> MirrorOutcome:
        entity = MirrorEntity.ORGANIZATION
        params = _organization_params(organization)
        await self._free_legacy_id(
            params, table="organizations", column="legacy_attio_id", key_column="attio_record_id"
        )
        stats = await self._interaction_write(
            table="core.organization_interaction_stats",
            key="organization_id",
            stats=organization.interaction_stats,
        )
        return await self._guarded(
            entity,
            organization.attio_record_id,
            lambda: self._write_row(
                entity=entity,
                table="organizations",
                find_where="attio_record_id = :attio_record_id",
                params=params,
                columns=self._organization_columns(),
                links_for=lambda org_id: EventLinks(organization_id=org_id),
                synced_at=True,
                children=self._domain_children(organization.domains),
                stats=stats,
                links=(
                    LinkTitles(spec=ORGANIZATION_TYPE, titles=organization.types),
                    LinkTitles(spec=ORGANIZATION_SECTOR_FOCUS, titles=organization.sector_focus),
                    LinkTitles(spec=ORGANIZATION_STAGE_FOCUS, titles=organization.stage_focus),
                    LinkTitles(
                        spec=ORGANIZATION_GEOGRAPHIC_FOCUS, titles=organization.geographic_focus
                    ),
                    LinkTitles(spec=ORGANIZATION_CATEGORIES, titles=organization.categories),
                ),
            ),
        )

    @_contained(MirrorEntity.ORGANIZATION)
    async def ensure_organization(self, attio_record_id: str, name: str) -> MirrorOutcome:
        entity = MirrorEntity.ORGANIZATION
        return await self._guarded(
            entity,
            attio_record_id,
            lambda: self._write_row(
                entity=entity,
                table="organizations",
                find_where="attio_record_id = :attio_record_id",
                params={"attio_record_id": attio_record_id, "name": name},
                columns=(("attio_record_id", ":attio_record_id"), ("name", ":name")),
                links_for=lambda org_id: EventLinks(organization_id=org_id),
                ensure_only=True,
            ),
        )

    @_contained(MirrorEntity.ORGANIZATION)
    async def remove_organization(self, attio_record_id: str) -> MirrorOutcome:
        entity = MirrorEntity.ORGANIZATION
        return await self._guarded(
            entity,
            attio_record_id,
            lambda: self._remove_row(
                entity=entity,
                table="organizations",
                find_where="attio_record_id = :key",
                params={"key": attio_record_id},
                links_for=lambda org_id: EventLinks(organization_id=org_id),
            ),
        )

    # -- people -----------------------------------------------------------

    def _person_columns(self) -> Columns:
        return (
            ("attio_record_id", ":attio_record_id"),
            ("full_name", ":full_name"),
            ("organization_id", _ORG_ID),
            ("owner_user_id", _ORG_OWNER),
            ("job_title", ":job_title"),
            ("phone", ":phone"),
            ("relationship_status", ":relationship_status"),
            ("connection_strength", ":connection_strength"),
            ("contact_type", ":contact_type"),
            ("lead_source", ":lead_source"),
            ("lead_source_detail", ":lead_source_detail"),
            ("linkedin_url", ":linkedin_url"),
            ("angellist_url", ":angellist_url"),
            ("facebook_url", ":facebook_url"),
            ("instagram_url", ":instagram_url"),
            ("twitter_url", ":twitter_url"),
            ("twitter_follower_count", ":twitter_follower_count"),
            ("avatar_url", ":avatar_url"),
            ("legacy_attio_id", ":legacy_attio_id"),
            ("removed_at", "NULL"),
        )

    @_contained(MirrorEntity.PERSON)
    async def upsert_person(self, person: CorePerson) -> MirrorOutcome:
        entity = MirrorEntity.PERSON
        params = _person_params(person)
        await self._free_legacy_id(
            params, table="people", column="legacy_attio_id", key_column="attio_record_id"
        )
        stats = await self._interaction_write(
            table="core.person_interaction_stats",
            key="person_id",
            stats=person.interaction_stats,
        )
        return await self._guarded(
            entity,
            person.attio_record_id,
            lambda: self._write_row(
                entity=entity,
                table="people",
                find_where="attio_record_id = :attio_record_id",
                params=params,
                columns=self._person_columns(),
                links_for=lambda person_id: EventLinks(person_id=person_id),
                synced_at=True,
                children=self._email_children(person.emails),
                stats=stats,
                links=(
                    ()
                    if person.roles is None
                    else (LinkTitles(spec=PERSON_ROLES, titles=person.roles),)
                ),
            ),
        )

    @_contained(MirrorEntity.PERSON)
    async def ensure_person(self, attio_record_id: str, full_name: str) -> MirrorOutcome:
        entity = MirrorEntity.PERSON
        return await self._guarded(
            entity,
            attio_record_id,
            lambda: self._write_row(
                entity=entity,
                table="people",
                find_where="attio_record_id = :attio_record_id",
                params={"attio_record_id": attio_record_id, "full_name": full_name},
                columns=(("attio_record_id", ":attio_record_id"), ("full_name", ":full_name")),
                links_for=lambda person_id: EventLinks(person_id=person_id),
                ensure_only=True,
            ),
        )

    @_contained(MirrorEntity.PERSON)
    async def remove_person(self, attio_record_id: str) -> MirrorOutcome:
        entity = MirrorEntity.PERSON
        return await self._guarded(
            entity,
            attio_record_id,
            lambda: self._remove_row(
                entity=entity,
                table="people",
                find_where="attio_record_id = :key",
                params={"key": attio_record_id},
                links_for=lambda person_id: EventLinks(person_id=person_id),
            ),
        )

    # -- buyer and seller roles -------------------------------------------

    @_contained(MirrorEntity.BUYER_ROLE)
    async def upsert_buyer_role(self, role: CoreBuyerRole) -> MirrorOutcome:
        entity = MirrorEntity.BUYER_ROLE
        org_id = await self._lookup(
            "SELECT id FROM core.organizations WHERE attio_record_id = :key LIMIT 1",
            {"key": role.organization_attio_id},
        )
        if org_id is None:
            return self._skip(entity, parent_missing("organization"))
        sector_code = await self._target_sector_code(entity, role.target_vertical)
        params = _buyer_role_params(role, org_id, sector_code)
        await self._free_legacy_id(
            params, table="buyer_roles", column="legacy_entry_id", key_column="attio_entry_id"
        )
        return await self._guarded(
            entity,
            role.attio_entry_id,
            lambda: self._write_row(
                entity=entity,
                table="buyer_roles",
                find_where="attio_entry_id = :attio_entry_id",
                params=params,
                columns=_buyer_role_columns(),
                links_for=lambda _id: EventLinks(organization_id=org_id),
                synced_at=True,
                links=(
                    LinkTitles(
                        spec=BUYER_ROLE_GEOGRAPHIES,
                        titles=(*role.target_regions, *role.target_countries),
                    ),
                ),
            ),
        )

    async def _target_sector_code(self, entity: MirrorEntity, title: str | None) -> str | None:
        """Null while `ref` does not map the title; the role still writes."""
        if title is None:
            return None
        code = (await resolve_codes(self._session, BUYER_TARGET_SECTOR, (title,)))[title]
        if code is None:
            self._skip(entity, OPTION_MAP_MISSING)
        return code

    @_contained(MirrorEntity.BUYER_ROLE)
    async def remove_buyer_role(self, attio_entry_id: str) -> MirrorOutcome:
        entity = MirrorEntity.BUYER_ROLE
        return await self._guarded(
            entity,
            attio_entry_id,
            lambda: self._remove_row(
                entity=entity,
                table="buyer_roles",
                find_where="attio_entry_id = :key",
                params={"key": attio_entry_id},
                links_for=lambda _id: EventLinks(),
            ),
        )

    @_contained(MirrorEntity.SELLER_ROLE)
    async def upsert_seller_role(self, role: CoreSellerRole) -> MirrorOutcome:
        entity = MirrorEntity.SELLER_ROLE
        org_id = await self._lookup(
            "SELECT id FROM core.organizations WHERE attio_record_id = :key LIMIT 1",
            {"key": role.organization_attio_id},
        )
        if org_id is None:
            return self._skip(entity, parent_missing("organization"))
        params = _seller_role_params(role, org_id)
        await self._free_legacy_id(
            params, table="seller_roles", column="legacy_entry_id", key_column="attio_entry_id"
        )
        return await self._guarded(
            entity,
            role.attio_entry_id,
            lambda: self._write_row(
                entity=entity,
                table="seller_roles",
                find_where="attio_entry_id = :attio_entry_id",
                params=params,
                columns=_seller_role_columns(),
                links_for=lambda _id: EventLinks(organization_id=org_id),
                synced_at=True,
                links=(LinkTitles(spec=SELLER_ROLE_SECTORS, titles=role.sectors),),
            ),
        )

    @_contained(MirrorEntity.SELLER_ROLE)
    async def remove_seller_role(self, attio_entry_id: str) -> MirrorOutcome:
        entity = MirrorEntity.SELLER_ROLE
        return await self._guarded(
            entity,
            attio_entry_id,
            lambda: self._remove_row(
                entity=entity,
                table="seller_roles",
                find_where="attio_entry_id = :key",
                params={"key": attio_entry_id},
                links_for=lambda _id: EventLinks(),
            ),
        )

    # -- mandates ---------------------------------------------------------

    @_contained(MirrorEntity.MANDATE)
    async def upsert_mandate(self, mandate: CoreMandate) -> MirrorOutcome:
        entity = MirrorEntity.MANDATE
        # A deal that lost its buyer stops being a pairing.
        await self._retire_pair(mandate.attio_record_id)
        owner_key = mandate.owner_attio_id or mandate.creator_attio_id
        owner_id = await self._lookup(
            "SELECT id FROM core.users WHERE attio_workspace_member_id = :key LIMIT 1",
            {"key": owner_key},
        )
        if owner_id is None:
            return self._skip(entity, OWNER_MISSING)
        if mandate.owner_attio_id is None:
            _logger.info(
                "core mirror: deal %s has no owner; using its creator %s",
                mandate.attio_record_id,
                owner_key,
            )

        ref = (
            await self._session.execute(
                text(f"SELECT ({_STAGE_CODE}) AS stage_code, ({_STATUS_CODE}) AS status_code"),
                {
                    "stage_title": mandate.stage_title,
                    "status_title": mandate.status_title,
                    "record_id": mandate.attio_record_id,
                },
            )
        ).one()
        if ref.stage_code is None:
            return self._skip(entity, ref_missing("mandate_stages"))
        if ref.status_code is None:
            return self._skip(entity, ref_missing("mandate_statuses"))

        client = await self._mandate_client(mandate)
        if isinstance(client, SkipReason):
            return self._skip(entity, client)
        seller_role_id, buyer_role_id, person_id = client

        params: dict[str, BindValue] = {
            "attio_record_id": mandate.attio_record_id,
            "code_name": mandate.attio_record_id,
            "name": mandate.name,
            "side": mandate.side,
            "stage_code": ref.stage_code,
            "status_code": ref.status_code,
            "client_seller_role_id": seller_role_id,
            "client_buyer_role_id": buyer_role_id,
            "client_person_id": person_id,
            "owner_user_id": owner_id,
            "deal_value_usd": mandate.deal_value_usd,
            "estimated_deal_value_usd": mandate.estimated_deal_value_usd,
            "start_on": mandate.start_on,
            "expiry_on": mandate.expiry_on,
            "contract_signed_on": mandate.contract_signed_on,
            "exclusivity_on": mandate.exclusivity_on,
            "expected_close_on": mandate.expected_close_on,
            "legacy_attio_id": mandate.legacy_attio_id,
        }
        columns: Columns = (
            ("attio_record_id", ":attio_record_id"),
            # Deal_V2 carries no code name; the Attio id is stable and unique.
            ("code_name", ":code_name"),
            ("name", ":name"),
            ("side", ":side"),
            ("stage_code", ":stage_code"),
            ("status_code", ":status_code"),
            ("client_seller_role_id", ":client_seller_role_id"),
            ("client_buyer_role_id", ":client_buyer_role_id"),
            ("client_person_id", ":client_person_id"),
            ("owner_user_id", ":owner_user_id"),
            ("deal_value_usd", ":deal_value_usd"),
            ("estimated_deal_value_usd", ":estimated_deal_value_usd"),
            ("start_on", ":start_on"),
            ("expiry_on", ":expiry_on"),
            ("contract_signed_on", ":contract_signed_on"),
            ("exclusivity_on", ":exclusivity_on"),
            ("expected_close_on", ":expected_close_on"),
            ("legacy_attio_id", ":legacy_attio_id"),
            ("removed_at", "NULL"),
        )
        stats = await self._mandate_stats_write(mandate.interaction_stats)
        return await self._guarded(
            entity,
            mandate.attio_record_id,
            lambda: self._write_row(
                entity=entity,
                table="mandates",
                find_where="attio_record_id = :attio_record_id",
                params=params,
                columns=columns,
                links_for=lambda mandate_id: EventLinks(mandate_id=mandate_id),
                synced_at=True,
                stats=stats,
            ),
        )

    async def _mandate_client(
        self, mandate: CoreMandate
    ) -> tuple[UUID | None, UUID | None, UUID | None] | SkipReason:
        """(seller role, buyer role, person) for the side's NOT NULL client rule."""
        if mandate.side == "sell" and mandate.client_attio_id is not None:
            seller_role = await self._lookup(
                "SELECT sr.id FROM core.seller_roles sr "
                "JOIN core.organizations o ON o.id = sr.organization_id "
                "WHERE o.attio_record_id = :key AND sr.removed_at IS NULL "
                "ORDER BY sr.is_active DESC, sr.created_at LIMIT 1",
                {"key": mandate.client_attio_id},
            )
            if seller_role is None:
                return parent_missing("seller_role")
            return seller_role, None, None
        if mandate.side == "buy" and mandate.client_attio_id is not None:
            buyer_role = await self._lookup(
                "SELECT br.id FROM core.buyer_roles br "
                "JOIN core.organizations o ON o.id = br.organization_id "
                "WHERE o.attio_record_id = :key AND br.removed_at IS NULL "
                "ORDER BY br.is_active DESC, br.created_at LIMIT 1",
                {"key": mandate.client_attio_id},
            )
            if buyer_role is not None:
                return None, buyer_role, None
            person = await self._lookup(
                "SELECT id FROM core.people WHERE attio_record_id = :key LIMIT 1",
                {"key": mandate.client_attio_id},
            )
            if person is not None:
                return None, None, person
            return parent_missing("buyer_role")
        return parent_missing("client")

    @_contained(MirrorEntity.MANDATE)
    async def remove_mandate(self, attio_record_id: str) -> MirrorOutcome:
        entity = MirrorEntity.MANDATE
        await self._retire_pair(attio_record_id)
        return await self._guarded(
            entity,
            attio_record_id,
            lambda: self._remove_row(
                entity=entity,
                table="mandates",
                find_where="attio_record_id = :key",
                params={"key": attio_record_id},
                links_for=lambda mandate_id: EventLinks(mandate_id=mandate_id),
            ),
        )

    # -- buyer–seller pairings ---------------------------------------------

    async def _retire(
        self,
        entity: MirrorEntity,
        table: str,
        key_column: str,
        key: str,
        links_for: Callable[[UUID], EventLinks],
    ) -> None:
        """Soft-removes the live row a deal held as the other kind, if there is one."""
        live = await self._lookup(
            f"SELECT id FROM core.{table} WHERE {key_column} = :key AND removed_at IS NULL",
            {"key": key},
        )
        if live is None:
            return
        await self._guarded(
            entity,
            key,
            lambda: self._remove_row(
                entity=entity,
                table=table,
                find_where=f"{key_column} = :key",
                params={"key": key},
                links_for=links_for,
            ),
        )

    async def _retire_pair(self, attio_record_id: str) -> None:
        await self._retire(
            MirrorEntity.COUNTERPARTY,
            "counterparties",
            "attio_pair_deal_record_id",
            attio_record_id,
            lambda counterparty_id: EventLinks(counterparty_id=counterparty_id),
        )

    @_contained(MirrorEntity.COUNTERPARTY)
    async def upsert_pair_deal(self, pair: CorePairDeal) -> MirrorOutcome:
        entity = MirrorEntity.COUNTERPARTY
        ref = (
            await self._session.execute(
                text(f"SELECT ({_STAGE_CODE}) AS stage_code, ({_STATUS_CODE}) AS status_code"),
                {
                    "stage_title": pair.stage_title,
                    "status_title": pair.status_title,
                    "record_id": pair.attio_record_id,
                },
            )
        ).one()
        if ref.stage_code is None:
            return self._skip(entity, ref_missing("mandate_stages"))
        if ref.status_code is None:
            return self._skip(entity, ref_missing("mandate_statuses"))
        seller = (
            await self._session.execute(
                text(
                    "SELECT sr.id AS role_id, sr.organization_id FROM core.seller_roles sr "
                    "JOIN core.organizations o ON o.id = sr.organization_id "
                    "WHERE o.attio_record_id = :key AND sr.removed_at IS NULL "
                    "ORDER BY sr.is_active DESC, sr.created_at LIMIT 1"
                ),
                {"key": pair.seller_attio_id},
            )
        ).one_or_none()
        if seller is None:
            return self._skip(entity, parent_missing("seller_role"))
        owner_id = await self._lookup(
            "SELECT id FROM core.users WHERE attio_workspace_member_id = :key LIMIT 1",
            {"key": pair.owner_attio_id or pair.creator_attio_id},
        )
        # The buyer's own buy-side mandate; an active one wins, then the newest.
        mandate_id = await self._lookup(
            "SELECT m.id FROM core.mandates m "
            "JOIN core.buyer_roles br ON br.id = m.client_buyer_role_id "
            "JOIN core.organizations o ON o.id = br.organization_id "
            "WHERE o.attio_record_id = :buyer AND m.side = 'buy' AND m.removed_at IS NULL "
            "AND m.attio_record_id IS DISTINCT FROM :pair "
            "ORDER BY (m.status_code = 'active') DESC, m.created_at DESC LIMIT 1",
            {"buyer": pair.buyer_attio_id, "pair": pair.attio_record_id},
        )
        buy_side = None
        if mandate_id is None:
            buy_side = await self._buy_side_plan(pair, ref.stage_code, owner_id)
            if isinstance(buy_side, SkipReason):
                return self._skip(entity, buy_side)
        status = counterparty_status(ref.stage_code, ref.status_code)
        passed_reason = f"Marked {ref.status_code} in Attio" if status == "passed" else None
        params: dict[str, BindValue] = {
            "attio_pair_deal_record_id": pair.attio_record_id,
            "organization_id": seller.organization_id,
            "seller_role_id": seller.role_id,
            "status_code": status,
            "passed_reason": passed_reason,
            "owner_user_id": owner_id,
        }
        columns: Columns = (
            ("attio_pair_deal_record_id", ":attio_pair_deal_record_id"),
            ("mandate_id", ":mandate_id"),
            ("mandate_side", "'buy'"),
            ("organization_id", ":organization_id"),
            ("seller_role_id", ":seller_role_id"),
            ("status_code", ":status_code"),
            ("passed_reason", ":passed_reason"),
            ("owner_user_id", ":owner_user_id"),
            ("source", "'attio'"),
            ("removed_at", "NULL"),
        )

        async def write() -> MirrorOutcome:
            target = mandate_id if buy_side is None else await self._open_buy_side(buy_side)
            params["mandate_id"] = target
            before = await self._session.execute(
                text(
                    "SELECT status_code FROM core.counterparties "
                    "WHERE attio_pair_deal_record_id = :key"
                ),
                {"key": pair.attio_record_id},
            )
            previous = before.scalar_one_or_none()
            outcome = await self._write_row(
                entity=entity,
                table="counterparties",
                find_where="attio_pair_deal_record_id = :attio_pair_deal_record_id",
                params=params,
                columns=columns,
                links_for=lambda counterparty_id: EventLinks(
                    counterparty_id=counterparty_id,
                    mandate_id=target,
                    organization_id=seller.organization_id,
                ),
            )
            if previous != status:
                await self._enter_status(
                    pair.attio_record_id, status, passed_reason, moved=previous is not None
                )
            return outcome

        outcome = await self._guarded(entity, pair.attio_record_id, write)
        if outcome is not MirrorOutcome.SKIPPED:
            # The dual write used to mirror a pairing as a mandate; that row goes once it lands.
            await self._retire(
                MirrorEntity.MANDATE,
                "mandates",
                "attio_record_id",
                pair.attio_record_id,
                lambda old_mandate: EventLinks(mandate_id=old_mandate),
            )
        return outcome

    async def _buy_side_plan(
        self, pair: CorePairDeal, stage_code: str, owner_id: UUID | None
    ) -> "_BuySidePlan | SkipReason":
        """What the buyer's first pairing needs to open the buyer's buy-side mandate."""
        if owner_id is None:
            return OWNER_MISSING
        buyer = (
            await self._session.execute(
                text(
                    "SELECT br.id AS role_id, o.name FROM core.buyer_roles br "
                    "JOIN core.organizations o ON o.id = br.organization_id "
                    "WHERE o.attio_record_id = :key AND br.removed_at IS NULL "
                    "ORDER BY br.is_active DESC, br.created_at LIMIT 1"
                ),
                {"key": pair.buyer_attio_id},
            )
        ).one_or_none()
        if buyer is None:
            return parent_missing("buyer_role")
        return _BuySidePlan(
            code_name=f"buy-side:{pair.buyer_attio_id}",
            name=f"{buyer.name} buy-side",
            stage_code=stage_code,
            buyer_role_id=buyer.role_id,
            owner_id=owner_id,
        )

    async def _open_buy_side(self, plan: "_BuySidePlan") -> UUID:
        """Opens the buyer's mandate once; Attio has no deal for it, so later syncs leave it."""
        params: dict[str, BindValue] = {
            "code_name": plan.code_name,
            "name": plan.name,
            "stage_code": plan.stage_code,
            "client_buyer_role_id": plan.buyer_role_id,
            "owner_user_id": plan.owner_id,
        }
        columns: Columns = (
            ("code_name", ":code_name"),
            ("name", ":name"),
            ("side", "'buy'"),
            ("stage_code", ":stage_code"),
            ("status_code", "'active'"),
            ("client_buyer_role_id", ":client_buyer_role_id"),
            ("owner_user_id", ":owner_user_id"),
        )
        outcome = await self._write_row(
            entity=MirrorEntity.MANDATE,
            table="mandates",
            find_where="code_name = :code_name",
            params=params,
            columns=columns,
            links_for=lambda mandate_id: EventLinks(mandate_id=mandate_id),
            ensure_only=True,
        )
        self._tally.record(MirrorEntity.MANDATE, outcome)
        found = await self._find("core.mandates", "code_name = :code_name", params)
        if found is None:
            raise RuntimeError(f"buy-side mandate {plan.code_name} vanished after its insert")
        return found

    async def _enter_status(
        self, pair_key: str, status: str, passed_reason: str | None, *, moved: bool
    ) -> None:
        """The DDL keeps the status history in step with the counterparty's status."""
        if moved:
            await self._session.execute(
                text(
                    "UPDATE core.counterparties SET status_changed_at = now() "
                    "WHERE attio_pair_deal_record_id = :key"
                ),
                {"key": pair_key},
            )
        await self._session.execute(
            text(
                "UPDATE core.counterparty_status_history h SET left_at = now() "
                "FROM core.counterparties c WHERE c.attio_pair_deal_record_id = :key "
                "AND h.counterparty_id = c.id AND h.left_at IS NULL"
            ),
            {"key": pair_key},
        )
        await self._session.execute(
            text(
                "INSERT INTO core.counterparty_status_history (counterparty_id, status_code, "
                "entered_at, passed_reason, source) SELECT id, :status, now(), :reason, 'attio' "
                "FROM core.counterparties WHERE attio_pair_deal_record_id = :key"
            ),
            {"key": pair_key, "status": status, "reason": passed_reason},
        )

    # -- notes and meetings ----------------------------------------------

    @_contained(MirrorEntity.NOTE)
    async def upsert_note(self, note: CoreNote) -> MirrorOutcome:
        entity = MirrorEntity.NOTE
        if note.noted_at is None:
            return self._skip(entity, INVALID_VALUE)
        org_id = await self._lookup_optional(
            "SELECT id FROM core.organizations WHERE attio_record_id = :key LIMIT 1",
            note.organization_attio_id,
        )
        person_id = await self._lookup_optional(
            "SELECT id FROM core.people WHERE attio_record_id = :key LIMIT 1",
            note.person_attio_id,
        )
        params: dict[str, BindValue] = {
            "attio_record_id": note.attio_record_id,
            "note_type": note.note_type,
            "primary_role": note.primary_role,
            "content": note.content,
            "noted_at": note.noted_at,
            "organization_id": org_id,
            "person_id": person_id,
            "buyer_role_entry_id": note.buyer_role_attio_entry_id,
            "seller_role_entry_id": note.seller_role_attio_entry_id,
            "legacy_note_id": note.legacy_note_id,
        }
        await self._free_legacy_id(
            params, table="notes", column="legacy_note_id", key_column="attio_record_id"
        )
        columns: Columns = (
            ("attio_record_id", ":attio_record_id"),
            ("note_type", ":note_type"),
            ("primary_role", ":primary_role"),
            ("content", ":content"),
            ("noted_at", ":noted_at"),
            ("organization_id", ":organization_id"),
            ("person_id", ":person_id"),
            ("buyer_role_id", _BUYER_ROLE_ID),
            ("seller_role_id", _SELLER_ROLE_ID),
            ("legacy_note_id", ":legacy_note_id"),
            ("removed_at", "NULL"),
        )
        return await self._guarded(
            entity,
            note.attio_record_id,
            lambda: self._write_row(
                entity=entity,
                table="notes",
                find_where="attio_record_id = :attio_record_id",
                params=params,
                columns=columns,
                links_for=lambda note_id: EventLinks(organization_id=org_id, person_id=person_id),
            ),
        )

    @_contained(MirrorEntity.NOTE)
    async def remove_note(self, attio_record_id: str) -> MirrorOutcome:
        entity = MirrorEntity.NOTE
        return await self._guarded(
            entity,
            attio_record_id,
            lambda: self._remove_row(
                entity=entity,
                table="notes",
                find_where="attio_record_id = :key",
                params={"key": attio_record_id},
                links_for=lambda _id: EventLinks(),
            ),
        )

    async def _lookup_optional(self, sql: str, key: str | None) -> UUID | None:
        if key is None:
            return None
        return await self._lookup(sql, {"key": key})

    @_contained(MirrorEntity.MEETING)
    async def upsert_meeting(self, meeting: CoreMeeting) -> MirrorOutcome:
        entity = MirrorEntity.MEETING
        org_id = await self._lookup_optional(
            "SELECT id FROM core.organizations WHERE attio_record_id = :key LIMIT 1",
            meeting.organization_attio_id,
        )
        params: dict[str, BindValue] = {
            "install_id": meeting.install_id,
            "local_recording_id": meeting.local_recording_id,
            "status": meeting.status,
            "occurred_at": meeting.occurred_at,
            "title": meeting.title,
            "duration_seconds": meeting.duration_seconds,
            "counterparty_role": meeting.counterparty_role,
            "organization_id": org_id,
            "attio_note_record_id": meeting.attio_note_record_id,
            "summary_started_at": meeting.summary_started_at,
        }
        columns: Columns = (
            ("install_id", ":install_id"),
            ("local_recording_id", ":local_recording_id"),
            ("status", ":status"),
            ("occurred_at", ":occurred_at"),
            ("title", ":title"),
            ("duration_seconds", ":duration_seconds"),
            ("counterparty_role", ":counterparty_role"),
            ("organization_id", ":organization_id"),
            ("attio_note_record_id", ":attio_note_record_id"),
            ("summary_started_at", ":summary_started_at"),
        )
        return await self._guarded(
            entity,
            f"{meeting.install_id}/{meeting.local_recording_id}",
            lambda: self._write_row(
                entity=entity,
                table="meetings",
                schema="comms",
                find_where="install_id = :install_id AND local_recording_id = :local_recording_id",
                params=params,
                columns=columns,
                links_for=lambda _id: EventLinks(organization_id=org_id),
            ),
        )

    # -- connection strength ------------------------------------------------

    @_contained(MirrorEntity.ORGANIZATION)
    async def set_organization_score(self, attio_record_id: str, score: Decimal) -> MirrorOutcome:
        return await self._set_score(
            MirrorEntity.ORGANIZATION,
            attio_record_id,
            score,
            parent_table="organizations",
            stats_table="core.organization_interaction_stats",
            key="organization_id",
            links_for=lambda org_id: EventLinks(organization_id=org_id),
        )

    @_contained(MirrorEntity.PERSON)
    async def set_person_score(self, attio_record_id: str, score: Decimal) -> MirrorOutcome:
        return await self._set_score(
            MirrorEntity.PERSON,
            attio_record_id,
            score,
            parent_table="people",
            stats_table="core.person_interaction_stats",
            key="person_id",
            links_for=lambda person_id: EventLinks(person_id=person_id),
        )

    async def _set_score(
        self,
        entity: MirrorEntity,
        attio_record_id: str,
        score: Decimal,
        *,
        parent_table: str,
        stats_table: str,
        key: str,
        links_for: Callable[[UUID], EventLinks],
    ) -> MirrorOutcome:
        # The score lives only in Postgres, so it reaches core from the engine, not a webhook.
        parent_id = await self._lookup(
            f"SELECT id FROM core.{parent_table} WHERE attio_record_id = :key LIMIT 1",  # noqa: S608
            {"key": attio_record_id},
        )
        if parent_id is None:
            return self._skip(entity, parent_missing(parent_table))
        write = StatsWrite(table=stats_table, key=key, columns={"connection_strength_score": score})

        async def apply() -> MirrorOutcome:
            plan = await plan_stats(self._session, write, parent_id)
            if not plan.changed:
                return MirrorOutcome.UNCHANGED
            event_id = await self._record(entity, "synced", links_for(parent_id), parent_id)
            await apply_stats(self._session, plan, event_id=event_id)
            return MirrorOutcome.WRITTEN

        return await self._guarded(entity, attio_record_id, apply)


def _organization_params(org: CoreOrganization) -> dict[str, BindValue]:
    return {
        "attio_record_id": org.attio_record_id,
        "name": org.name,
        "description": org.description,
        "hq_country": org.hq_country,
        "region": org.region,
        "owner_attio_id": org.owner_attio_id,
        "relationship_status": org.relationship_status,
        "connection_strength": org.connection_strength,
        "employee_range": org.employee_range,
        "estimated_arr": org.estimated_arr,
        "lead_source": org.lead_source,
        "funding_raised_usd": org.funding_raised_usd,
        "founded_on": org.founded_on,
        "ticket_size_text": org.ticket_size_text,
        "client_type_text": org.client_type_text,
        "logo_url": org.logo_url,
        "linkedin_url": org.linkedin_url,
        "angellist_url": org.angellist_url,
        "facebook_url": org.facebook_url,
        "instagram_url": org.instagram_url,
        "twitter_url": org.twitter_url,
        "twitter_follower_count": org.twitter_follower_count,
        "source_place_id": org.source_place_id,
        "is_active": org.is_active,
        "avatar_url": org.avatar_url,
        "legacy_attio_id": org.legacy_attio_id,
    }


def _person_params(person: CorePerson) -> dict[str, BindValue]:
    return {
        "attio_record_id": person.attio_record_id,
        "full_name": person.full_name,
        "company_attio_id": person.company_attio_id,
        "owner_attio_id": person.owner_attio_id,
        "job_title": person.job_title,
        "phone": person.phone,
        "relationship_status": person.relationship_status,
        "connection_strength": person.connection_strength,
        "contact_type": person.contact_type,
        "lead_source": person.lead_source,
        "lead_source_detail": person.lead_source_detail,
        "linkedin_url": person.linkedin_url,
        "angellist_url": person.angellist_url,
        "facebook_url": person.facebook_url,
        "instagram_url": person.instagram_url,
        "twitter_url": person.twitter_url,
        "twitter_follower_count": person.twitter_follower_count,
        "avatar_url": person.avatar_url,
        "legacy_attio_id": person.legacy_attio_id,
    }


def _buyer_role_params(
    role: CoreBuyerRole, org_id: UUID, target_sector_code: str | None
) -> dict[str, BindValue]:
    return {
        "attio_entry_id": role.attio_entry_id,
        "legacy_entry_id": role.legacy_entry_id,
        "organization_id": org_id,
        "target_sector_code": target_sector_code,
        "is_active": role.is_active,
        "model": role.model,
        "mandate_status": role.mandate_status,
        "deal_structure": role.deal_structure,
        "relationship_warmth": role.relationship_warmth,
        "ebitda_floor_usd": role.ebitda_floor_usd,
        "ebitda_ceiling_usd": role.ebitda_ceiling_usd,
        "check_size_min_usd": role.check_size_min_usd,
        "check_size_max_usd": role.check_size_max_usd,
        "ev_ceiling_usd": role.ev_ceiling_usd,
        "estimated_aum_usd": role.estimated_aum_usd,
        "earnout_tolerance": role.earnout_tolerance,
        "profitable_only": role.profitable_only,
        "investment_strategy": role.investment_strategy,
        "notes": role.notes,
        "acquisition_enrichment": role.acquisition_enrichment,
        "notable_investments": role.notable_investments,
        "key_personnel": role.key_personnel,
        "prior_gcc_acquisition": role.prior_gcc_acquisition,
        "target_stage_text": role.target_stage_text,
        "ticket_size_text": role.ticket_size_text,
        "key_contact_attio_id": role.key_contact_attio_id,
        "last_mandate_briefing_on": role.last_mandate_briefing_on,
        "deals_introduced": role.deals_introduced,
        "deals_converted": role.deals_converted,
    }


def _buyer_role_columns() -> Columns:
    return (
        ("attio_entry_id", ":attio_entry_id"),
        ("legacy_entry_id", ":legacy_entry_id"),
        ("organization_id", ":organization_id"),
        ("target_sector_code", ":target_sector_code"),
        ("is_active", ":is_active"),
        ("model", ":model"),
        ("mandate_status", ":mandate_status"),
        ("deal_structure", ":deal_structure"),
        ("relationship_warmth", ":relationship_warmth"),
        ("ebitda_floor_usd", ":ebitda_floor_usd"),
        ("ebitda_ceiling_usd", ":ebitda_ceiling_usd"),
        ("check_size_min_usd", ":check_size_min_usd"),
        ("check_size_max_usd", ":check_size_max_usd"),
        ("ev_ceiling_usd", ":ev_ceiling_usd"),
        ("estimated_aum_usd", ":estimated_aum_usd"),
        ("earnout_tolerance", ":earnout_tolerance"),
        ("profitable_only", ":profitable_only"),
        ("investment_strategy", ":investment_strategy"),
        ("notes", ":notes"),
        ("acquisition_enrichment", ":acquisition_enrichment"),
        ("notable_investments", ":notable_investments"),
        ("key_personnel", ":key_personnel"),
        ("prior_gcc_acquisition", ":prior_gcc_acquisition"),
        ("target_stage_text", ":target_stage_text"),
        ("ticket_size_text", ":ticket_size_text"),
        ("key_contact_person_id", _PERSON_ID),
        ("last_mandate_briefing_on", ":last_mandate_briefing_on"),
        ("deals_introduced", ":deals_introduced"),
        ("deals_converted", ":deals_converted"),
        ("removed_at", "NULL"),
    )


_SELLER_ROLE_FIELDS: tuple[str, ...] = (
    "outreach_tier",
    "appetite_signal",
    "relationship_status",
    "sell_timeline",
    "last_attempt_channel",
    "last_attempt_outcome",
    "last_attempt_on",
    "re_engage_on",
    "lead_priority",
    "quality_check",
    "funding_stage",
    "lead_quality_score",
    "routing_reason",
    "recommended_referral",
    "data_consent",
    "include_in_benchmark",
    "years_active",
    "location_count",
    "headcount",
    "days_to_get_paid",
    "est_revenue_usd",
    "est_ebitda_usd",
    "ebitda_adjusted_usd",
    "owner_salary_usd",
    "revenue_last_full_year_usd",
    "revenue_year_before_usd",
    "annual_rent_cost_usd",
    "valuation_low_usd",
    "valuation_mid_usd",
    "valuation_high_usd",
    "implied_ev_low_usd",
    "implied_ev_high_usd",
    "gross_margin_pct",
    "ebitda_deducts_salary",
    "largest_customer_revenue_pct",
    "repeat_revenue_pct",
    "readiness_score",
    "readiness_band",
    "benchmark_score",
    "benchmark_band",
    "benchmark_quartile",
    "benchmark_review",
    "review_note",
    "headline_flag",
    "pct_ebitda_margin",
    "pct_revenue_growth",
    "pct_revenue_per_employee",
    "pct_concentration",
    "pct_gross_margin",
    "pct_premises_cost",
    "pct_recurring_revenue",
    "pct_capital_efficiency",
    "pct_revenue_scale",
    "is_active",
)


def _seller_role_params(role: CoreSellerRole, org_id: UUID) -> dict[str, BindValue]:
    params: dict[str, BindValue] = {
        "attio_entry_id": role.attio_entry_id,
        "legacy_entry_id": role.legacy_entry_id,
        "organization_id": org_id,
    }
    for field in _SELLER_ROLE_FIELDS:
        params[field] = getattr(role, field)
    return params


def _seller_role_columns() -> Columns:
    return (
        ("attio_entry_id", ":attio_entry_id"),
        ("legacy_entry_id", ":legacy_entry_id"),
        ("organization_id", ":organization_id"),
        *((field, f":{field}") for field in _SELLER_ROLE_FIELDS),
        ("removed_at", "NULL"),
    )


class NoopCoreMirror:
    """Returned while `CRM_CORE_DUAL_WRITE` is off. Writes nothing and counts nothing."""

    def __init__(self) -> None:
        self._tally = MirrorTally()

    @property
    def tally(self) -> MirrorTally:
        return self._tally

    async def upsert_user(self, user: CoreUser) -> MirrorOutcome:
        return MirrorOutcome.UNCHANGED

    async def upsert_organization(self, organization: CoreOrganization) -> MirrorOutcome:
        return MirrorOutcome.UNCHANGED

    async def ensure_organization(self, attio_record_id: str, name: str) -> MirrorOutcome:
        return MirrorOutcome.UNCHANGED

    async def remove_organization(self, attio_record_id: str) -> MirrorOutcome:
        return MirrorOutcome.UNCHANGED

    async def upsert_person(self, person: CorePerson) -> MirrorOutcome:
        return MirrorOutcome.UNCHANGED

    async def ensure_person(self, attio_record_id: str, full_name: str) -> MirrorOutcome:
        return MirrorOutcome.UNCHANGED

    async def remove_person(self, attio_record_id: str) -> MirrorOutcome:
        return MirrorOutcome.UNCHANGED

    async def upsert_buyer_role(self, role: CoreBuyerRole) -> MirrorOutcome:
        return MirrorOutcome.UNCHANGED

    async def remove_buyer_role(self, attio_entry_id: str) -> MirrorOutcome:
        return MirrorOutcome.UNCHANGED

    async def upsert_seller_role(self, role: CoreSellerRole) -> MirrorOutcome:
        return MirrorOutcome.UNCHANGED

    async def remove_seller_role(self, attio_entry_id: str) -> MirrorOutcome:
        return MirrorOutcome.UNCHANGED

    async def upsert_mandate(self, mandate: CoreMandate) -> MirrorOutcome:
        return MirrorOutcome.UNCHANGED

    async def remove_mandate(self, attio_record_id: str) -> MirrorOutcome:
        return MirrorOutcome.UNCHANGED

    async def upsert_pair_deal(self, pair: CorePairDeal) -> MirrorOutcome:
        return MirrorOutcome.UNCHANGED

    async def upsert_note(self, note: CoreNote) -> MirrorOutcome:
        return MirrorOutcome.UNCHANGED

    async def remove_note(self, attio_record_id: str) -> MirrorOutcome:
        return MirrorOutcome.UNCHANGED

    async def upsert_meeting(self, meeting: CoreMeeting) -> MirrorOutcome:
        return MirrorOutcome.UNCHANGED

    async def set_organization_score(self, attio_record_id: str, score: Decimal) -> MirrorOutcome:
        return MirrorOutcome.UNCHANGED

    async def set_person_score(self, attio_record_id: str, score: Decimal) -> MirrorOutcome:
        return MirrorOutcome.UNCHANGED


def core_dual_write_enabled() -> bool:
    return get_settings().core_dual_write


def core_mirror(
    session: AsyncSession, event: MirrorEvent, *, tally: MirrorTally | None = None
) -> CoreMirrorPort:
    """The mirror for one business operation, or a no-op while the kill switch is off."""
    if not core_dual_write_enabled():
        return NoopCoreMirror()
    return SqlAlchemyCoreMirror(session, event, tally=tally)
