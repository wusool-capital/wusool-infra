"""One-off backfill of the public Attio mirror into the core schema (AZM-184).

Reuses the dual-write projection and mirror, so the backfill writes exactly the
rows the webhook writes. Two modes:

- `report` runs every write in one transaction and rolls it back, so the
  database's own constraints and triggers decide what would not fit.
- `write` commits each batch, so a stopped run resumes with `--areas` and
  `--from-batch`, and a rerun adds no rows and no events.

Guards Sinan asked for: a `database_error` stops the run in both modes, a row
a webhook updated after this run read it is skipped (`newer_in_core`), and a
row with an empty `raw_attio` is never written. Recovery is fix-forward:
correct the script and rerun.

Run only from the deployed toolkit image, never from a laptop:
`python -m app.modules.ddl_commands.scripts.core_backfill --mode report`
"""

import argparse
import asyncio
import csv
import json
import logging
import sys
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.attio import AttioClient, AttioClientProtocol
from app.modules.attio.config import get_settings as get_attio_settings
from app.modules.attio.domain.records import AttioRecord
from app.modules.attio.providers.attio.retry import get_with_retry, post_with_retry
from app.modules.crm import (
    CoreMirrorPort,
    CoreNote,
    MirrorEvent,
    MirrorOutcome,
    MirrorTally,
    SkipCode,
    SqlAlchemyCoreMirror,
)
from app.modules.ddl_commands.config import get_settings
from app.modules.ddl_commands.persistence import attio_sync as upsert
from app.modules.ddl_commands.persistence.attio_sync_types import NoteParams, SellerRoleParams
from app.modules.ddl_commands.persistence.core_projection import (
    project_buyer_role,
    project_mandate,
    project_note,
    project_organization,
    project_person,
    project_seller_role,
    project_user,
    write_core,
)
from app.modules.ddl_commands.persistence.database import get_sessionmaker, import_all_models
from app.modules.ddl_commands.scripts.core_backfill_copies import COPIES, CopySpec
from app.modules.ddl_commands.scripts.core_gap_report import run_report as run_core_gap_report
from app.modules.events import RawInput, SqlAlchemyEventRecorder
from app.modules.utilities.domain.logging import configure_logging

_logger = logging.getLogger("app.modules.ddl_commands.core_backfill")

Mode = Literal["report", "write"]

AREAS: tuple[str, ...] = (
    "users",
    "organizations",
    "people",
    "buyer_roles",
    "seller_roles",
    "mandates",
    "notes",
)
# Then the plain table copies, after the core rows they re-key to.
ALL_AREAS: tuple[str, ...] = AREAS + tuple(copy.name for copy in COPIES) + ("search_lists",)
# The Attio search lists that become core prospect lists; both look for sellers.
SEARCH_LISTS: tuple[tuple[str, str], ...] = (
    ("nursery_search", "Nursery Search"),
    ("pharmatech_search", "PharmaTech Search"),
)
# Select attributes that are not yes/no criteria; their values travel in the raw input.
_NOT_CRITERIA = frozenset({"subsector"})
_ANSWERS = {"yes": "yes", "no": "no", "unverified": "unverified"}
_COPY_BY_NAME = {copy.name: copy for copy in COPIES}
_BATCH_SIZE = 200
_ATTIO_PAGE = 500


class BackfillAborted(Exception):
    """A systemic fault, such as a missing grant: every later row would fail the same way."""


@dataclass(frozen=True, kw_only=True)
class SourceRow:
    """One public row to move: its Attio key, payload and soft-delete state."""

    key: str
    raw: AttioRecord
    removed: bool = False
    org_attio_id: str | None = None
    is_active: bool = True
    score: Decimal | None = None
    name: str | None = None
    email: str | None = None
    # A note already deleted in Attio: rebuilt from public, since Attio no longer returns it.
    note: CoreNote | None = None


@dataclass(frozen=True, kw_only=True)
class Unplaced:
    """A row the backfill did not write, with why and what to do about it."""

    area: str
    key: str
    reason: str
    proposed_action: str


@dataclass(frozen=True, kw_only=True)
class AreaSpec:
    """Where an area reads, how it writes, and which core row its freshness check reads."""

    name: str
    read: Callable[[AsyncSession], Awaitable[list[SourceRow]]]
    write: Callable[[CoreMirrorPort, SourceRow], Awaitable[MirrorOutcome]]
    remove: Callable[[CoreMirrorPort, str], Awaitable[MirrorOutcome]] | None = None
    freshness_sql: str | None = None


@dataclass
class RunResult:
    """Everything the run reports: counts per area and outcome, and every unplaced row."""

    run_id: str
    mode: Mode
    single_transaction: bool = False
    counts: Counter[str] = field(default_factory=Counter)
    unplaced: list[Unplaced] = field(default_factory=list)


_ACTIONS = {
    "raw_attio_missing": "Investigate: public row has no Attio payload",
    "newer_in_core": "None: a webhook already wrote newer data",
    "inactive_duplicate_role": "None: older duplicate role, skipped by decision",
    "local_only_note": "None: note never reached Attio, skipped by decision",
    "owner_missing": "Set the Deal Owner in Attio",
    "ref_missing:attio_option_map": "Add a ref.attio_option_map row or fix the value in Attio",
    "ref_missing:mandate_stages": "Map the stage in ref.attio_stage_map",
    "constraint_violation": "Fix the data in Attio",
    "invalid_value": "Fix the value in Attio or drop the row",
}


def _action(reason: str) -> str:
    if reason.startswith("parent_missing"):
        return "Create the missing parent (role, organisation or client) in Attio"
    return _ACTIONS.get(reason, "Review")


# -- reading public -----------------------------------------------------------


async def _rows(session: AsyncSession, sql: str) -> list[dict[str, object]]:
    result = await session.execute(text(sql))
    return [dict(row) for row in result.mappings()]


def _payload(value: object) -> AttioRecord:
    return cast(AttioRecord, value) if isinstance(value, dict) else cast(AttioRecord, {})


def _decimal(value: object) -> Decimal | None:
    return None if value is None else Decimal(str(value))


async def _read_users(session: AsyncSession) -> list[SourceRow]:
    rows = await _rows(
        session, "SELECT attio_id, name, email, active, raw_attio FROM users ORDER BY attio_id"
    )
    return [
        SourceRow(
            key=str(r["attio_id"]),
            raw=_payload(r["raw_attio"]),
            is_active=bool(r["active"]),
            name=str(r["name"]),
            email=cast(str | None, r["email"]),
        )
        for r in rows
    ]


async def _read_records(session: AsyncSession, table: str, score: bool) -> list[SourceRow]:
    score_col = "connection_strength_score" if score else "NULL"
    rows = await _rows(
        session,
        f"SELECT attio_id, raw_attio, removed_at IS NOT NULL AS removed, "  # noqa: S608
        f"{score_col} AS score FROM {table} ORDER BY attio_id",
    )
    return [
        SourceRow(
            key=str(r["attio_id"]),
            raw=_payload(r["raw_attio"]),
            removed=bool(r["removed"]),
            score=_decimal(r["score"]),
        )
        for r in rows
    ]


async def _read_roles(session: AsyncSession, table: str) -> list[SourceRow]:
    rows = await _rows(
        session,
        f"SELECT legacy_entry_id, org_attio_id, is_active, raw_attio, "  # noqa: S608
        f"removed_at IS NOT NULL AS removed FROM {table} "
        f"WHERE legacy_entry_id IS NOT NULL AND legacy_entry_id <> '' ORDER BY legacy_entry_id",
    )
    return [
        SourceRow(
            key=str(r["legacy_entry_id"]),
            raw=_payload(r["raw_attio"]),
            removed=bool(r["removed"]),
            org_attio_id=str(r["org_attio_id"]),
            is_active=r["is_active"] is not False,
        )
        for r in rows
    ]


async def _read_organizations(session: AsyncSession) -> list[SourceRow]:
    return await _read_records(session, "organizations", score=True)


async def _read_people(session: AsyncSession) -> list[SourceRow]:
    return await _read_records(session, "person", score=True)


def _is_pairing(row: SourceRow) -> bool:
    values = upsert.v.vals(row.raw)
    return bool(upsert.v.ref(values, "buyer_id")) and bool(upsert.v.ref(values, "seller_id"))


async def _read_deals(session: AsyncSession) -> list[SourceRow]:
    """Pairings last, so a buyer's own buy-side deal lands before its pairings attach (#572)."""
    rows = await _read_records(session, "deals", score=False)
    return sorted(rows, key=lambda row: (_is_pairing(row), row.key))


async def _read_buyer_roles(session: AsyncSession) -> list[SourceRow]:
    return await _read_roles(session, "buyer_roles")


async def _read_seller_roles(session: AsyncSession) -> list[SourceRow]:
    return await _read_roles(session, "seller_roles")


# -- writing core -------------------------------------------------------------


async def _write_user(mirror: CoreMirrorPort, row: SourceRow) -> MirrorOutcome:
    return await write_core(
        mirror,
        project_user(
            attio_workspace_member_id=row.key,
            name=row.name or row.key,
            email=row.email,
            is_active=row.is_active,
        ),
    )


async def _write_organization(mirror: CoreMirrorPort, row: SourceRow) -> MirrorOutcome:
    outcome = await write_core(mirror, project_organization(upsert._organization_params(row.raw)))
    if row.score is not None and outcome is not MirrorOutcome.SKIPPED:
        await mirror.set_organization_score(row.key, row.score)
    return outcome


async def _write_person(mirror: CoreMirrorPort, row: SourceRow) -> MirrorOutcome:
    outcome = await write_core(mirror, project_person(upsert._person_params(row.raw)))
    if row.score is not None and outcome is not MirrorOutcome.SKIPPED:
        await mirror.set_person_score(row.key, row.score)
    return outcome


async def _write_buyer_role(mirror: CoreMirrorPort, row: SourceRow) -> MirrorOutcome:
    params = upsert._buyer_role_params(row.org_attio_id or "", row.raw, row.is_active)
    return await write_core(mirror, project_buyer_role(params))


# numeric(5,2) score and percent columns on core.seller_roles, with their allowed range.
_SELLER_RANGES: dict[str, tuple[float, float]] = {
    **{
        name: (-999.99, 999.99)
        for name in (
            "readiness_score",
            "lead_quality_score",
            "benchmark_score",
            "gross_margin_pct",
            "pct_ebitda_margin",
            "pct_revenue_growth",
            "pct_revenue_per_employee",
            "pct_concentration",
            "pct_gross_margin",
            "pct_premises_cost",
            "pct_recurring_revenue",
            "pct_capital_efficiency",
            "pct_revenue_scale",
        )
    },
    "largest_customer_revenue_pct": (0, 100),
    "repeat_revenue_pct": (0, 100),
}


def _seller_params(row: SourceRow) -> tuple[SellerRoleParams, list[str]]:
    """The role's params with out-of-range scores emptied, and one reason per emptied field.

    One bad Attio value (a revenue typed into a percent) would otherwise refuse the whole role.
    """
    params = upsert._seller_role_params(row.org_attio_id or "", row.raw, row.is_active)
    values = cast(dict[str, float | None], params)
    bad = [
        name
        for name, (low, high) in _SELLER_RANGES.items()
        if isinstance(values.get(name), int | float)
        and not low <= cast(float, values[name]) <= high
    ]
    reasons = [f"invalid_value:{name}={values[name]}" for name in bad]
    return cast(SellerRoleParams, {**params, **dict.fromkeys(bad)}), reasons


async def _write_seller_role(mirror: CoreMirrorPort, row: SourceRow) -> MirrorOutcome:
    params, _reasons = _seller_params(row)
    return await write_core(mirror, project_seller_role(params))


async def _write_mandate(mirror: CoreMirrorPort, row: SourceRow) -> MirrorOutcome:
    return await write_core(mirror, project_mandate(upsert._deal_params(row.raw)))


def _note_params(row: SourceRow) -> tuple[NoteParams, list[str]]:
    """A note's params; without note_created_at, Attio's own record creation time stands in."""
    params = upsert._note_params(row.raw)
    if params["created_at"] is not None:
        return params, []
    created = cast(dict[str, str], row.raw).get("created_at")
    if not created:
        return params, []
    noted_at = datetime.fromisoformat(created.replace("Z", "+00:00"))
    return {**params, "created_at": noted_at}, ["inferred_value:noted_at=record_created_at"]


async def _write_note(mirror: CoreMirrorPort, row: SourceRow) -> MirrorOutcome:
    if row.note is not None:
        return await write_core(mirror, row.note)
    return await write_core(mirror, project_note(_note_params(row)[0]))


async def _remove_note(mirror: CoreMirrorPort, key: str) -> MirrorOutcome:
    return await mirror.remove_note(key)


_REMOVED_NOTES = (
    "SELECT n.attio_id, n.note_type, n.content, n.primary_role::text AS primary_role, "
    "n.created_at, n.organization_id, n.person_id, b.legacy_entry_id AS buyer_entry, "
    "s.legacy_entry_id AS seller_entry FROM notes n "
    "LEFT JOIN buyer_roles b ON b.id = n.buyer_role_id "
    "LEFT JOIN seller_roles s ON s.id = n.seller_role_id "
    "WHERE n.attio_id IS NOT NULL AND n.removed_at IS NOT NULL ORDER BY n.attio_id"
)


def _removed_note(r: dict[str, object]) -> SourceRow:
    key = str(r["attio_id"])
    note = CoreNote(
        attio_record_id=key,
        note_type=str(r["note_type"] or "manual").lower(),
        content=str(r["content"] or ""),
        primary_role=str(r["primary_role"]).lower() if r["primary_role"] else None,
        noted_at=cast(datetime | None, r["created_at"]),
        organization_attio_id=cast(str | None, r["organization_id"]),
        person_attio_id=cast(str | None, r["person_id"]),
        buyer_role_attio_entry_id=cast(str | None, r["buyer_entry"]),
        seller_role_attio_entry_id=cast(str | None, r["seller_entry"]),
    )
    raw = cast(AttioRecord, {"public_note": {k: str(v) for k, v in r.items() if v is not None}})
    return SourceRow(key=key, raw=raw, removed=True, note=note)


async def _remove_organization(mirror: CoreMirrorPort, key: str) -> MirrorOutcome:
    return await mirror.remove_organization(key)


async def _remove_person(mirror: CoreMirrorPort, key: str) -> MirrorOutcome:
    return await mirror.remove_person(key)


async def _remove_buyer_role(mirror: CoreMirrorPort, key: str) -> MirrorOutcome:
    return await mirror.remove_buyer_role(key)


async def _remove_seller_role(mirror: CoreMirrorPort, key: str) -> MirrorOutcome:
    return await mirror.remove_seller_role(key)


async def _remove_mandate(mirror: CoreMirrorPort, key: str) -> MirrorOutcome:
    return await mirror.remove_mandate(key)


def _freshness(table: str, key: str) -> str:
    return f"SELECT attio_synced_at FROM core.{table} WHERE {key} = :key"  # noqa: S608


# Whether a row's core twin is already removed; a pairing deal lives in core.counterparties.
_ALREADY_REMOVED = {
    "organizations": "SELECT removed_at IS NOT NULL FROM core.organizations "
    "WHERE attio_record_id = :key",
    "people": "SELECT removed_at IS NOT NULL FROM core.people WHERE attio_record_id = :key",
    "buyer_roles": "SELECT removed_at IS NOT NULL FROM core.buyer_roles "
    "WHERE attio_entry_id = :key",
    "seller_roles": "SELECT removed_at IS NOT NULL FROM core.seller_roles "
    "WHERE attio_entry_id = :key",
    "mandates": "SELECT bool_and(removed) FROM (SELECT removed_at IS NOT NULL AS removed "
    "FROM core.mandates WHERE attio_record_id = :key UNION ALL SELECT removed_at IS NOT NULL "
    "FROM core.counterparties WHERE attio_pair_deal_record_id = :key) r",
    "notes": "SELECT removed_at IS NOT NULL FROM core.notes WHERE attio_record_id = :key",
}


# -- notes come from Attio: public.notes keeps no payload for legacy_note_id --


async def _attio_notes(client: AttioClientProtocol) -> AsyncIterator[AttioRecord]:
    offset = 0
    while True:
        response = await post_with_retry(
            client, "/objects/note/records/query", {"limit": _ATTIO_PAGE, "offset": offset}
        )
        page = cast(list[AttioRecord], response.get("data", []))
        for record in page:
            yield record
        if len(page) < _ATTIO_PAGE:
            return
        offset += _ATTIO_PAGE


def _notes_reader(
    client: AttioClientProtocol, result: RunResult
) -> Callable[[AsyncSession], Awaitable[list[SourceRow]]]:
    async def read(session: AsyncSession) -> list[SourceRow]:
        local_only = await _rows(
            session, "SELECT id FROM notes WHERE attio_id IS NULL AND removed_at IS NULL"
        )
        for r in local_only:
            _unplace(result, "notes", str(r["id"]), "local_only_note")
        rows: list[SourceRow] = []
        async for record in _attio_notes(client):
            if upsert.in_scope(record):
                rows.append(SourceRow(key=upsert.v.record_id(record) or "", raw=record))
        live = {row.key for row in rows}
        removed = [_removed_note(r) for r in await _rows(session, _REMOVED_NOTES)]
        rows.extend(row for row in removed if row.key not in live)
        return sorted(rows, key=lambda row: row.key)

    return read


def build_areas(client: AttioClientProtocol, result: RunResult) -> dict[str, AreaSpec]:
    return {
        "users": AreaSpec(name="users", read=_read_users, write=_write_user),
        "organizations": AreaSpec(
            name="organizations",
            read=_read_organizations,
            write=_write_organization,
            remove=_remove_organization,
            freshness_sql=_freshness("organizations", "attio_record_id"),
        ),
        "people": AreaSpec(
            name="people",
            read=_read_people,
            write=_write_person,
            remove=_remove_person,
            freshness_sql=_freshness("people", "attio_record_id"),
        ),
        "buyer_roles": AreaSpec(
            name="buyer_roles",
            read=_read_buyer_roles,
            write=_write_buyer_role,
            remove=_remove_buyer_role,
            freshness_sql=_freshness("buyer_roles", "attio_entry_id"),
        ),
        "seller_roles": AreaSpec(
            name="seller_roles",
            read=_read_seller_roles,
            write=_write_seller_role,
            remove=_remove_seller_role,
            freshness_sql=_freshness("seller_roles", "attio_entry_id"),
        ),
        "mandates": AreaSpec(
            name="mandates",
            read=_read_deals,
            write=_write_mandate,
            remove=_remove_mandate,
            freshness_sql=_freshness("mandates", "attio_record_id"),
        ),
        "notes": AreaSpec(
            name="notes",
            read=_notes_reader(client, result),
            write=_write_note,
            remove=_remove_note,
        ),
    }


# -- the per-row engine -------------------------------------------------------


def _unplace(result: RunResult, area: str, key: str, reason: str) -> None:
    action = _action(reason)
    if (
        reason.startswith("parent_missing")
        and result.mode == "report"
        and not result.single_transaction
    ):
        # Each area rolls back, so a parent an earlier area would write is not visible here.
        action += " (may clear in the write run; confirm with --single-transaction on scratch)"
    result.unplaced.append(Unplaced(area=area, key=key, reason=reason, proposed_action=action))
    result.counts[f"{area}:skipped:{reason}"] += 1


async def _raw_input(session: AsyncSession, row: SourceRow) -> UUID:
    body = json.dumps(row.raw, sort_keys=True, default=str).encode()
    return await SqlAlchemyEventRecorder(session).record_raw_input(
        RawInput(
            source="backfill",
            content_type="application/json",
            body=body,
            external_id=f"attio:{row.key}",
        )
    )


def _fold(result: RunResult, area: str, key: str, tally: MirrorTally) -> None:
    """Counts the row's outcomes and lists every skip; a database error stops the run."""
    for line in tally.lines():
        if line.outcome is not MirrorOutcome.SKIPPED or not line.reason:
            result.counts[f"{area}:{line.entity}:{line.outcome}"] += line.count
            continue
        if line.reason.startswith(SkipCode.DATABASE_ERROR):
            raise BackfillAborted(f"{area} {key}: {line.reason}")
        for _ in range(line.count):
            _unplace(result, area, key, line.reason)


async def _move_row(
    session: AsyncSession,
    spec: AreaSpec,
    row: SourceRow,
    *,
    run_id: str,
    read_at: datetime,
    result: RunResult,
) -> None:
    if not row.raw and spec.name != "users":
        _unplace(result, spec.name, row.key, "raw_attio_missing")
        return
    if spec.name in ("buyer_roles", "seller_roles") and not row.is_active:
        _unplace(result, spec.name, row.key, "inactive_duplicate_role")
        return
    if spec.name == "seller_roles":
        # The role still moves; only the out-of-range fields are left empty and listed.
        for reason in _seller_params(row)[1]:
            _unplace(result, spec.name, row.key, reason)
    if spec.name == "notes" and row.note is None:
        for reason in _note_params(row)[1]:
            _unplace(result, spec.name, row.key, reason)
    if row.removed and spec.name in _ALREADY_REMOVED:
        already = (
            await session.execute(text(_ALREADY_REMOVED[spec.name]), {"key": row.key})
        ).scalar_one_or_none()
        if already:
            # Upsert-then-remove would clear and reset removed_at: two events on every rerun.
            result.counts[f"{spec.name}:already_removed"] += 1
            return
    if spec.freshness_sql is not None:
        synced = (
            await session.execute(text(spec.freshness_sql), {"key": row.key})
        ).scalar_one_or_none()
        if synced is not None and synced > read_at:
            _unplace(result, spec.name, row.key, "newer_in_core")
            return
    raw_input_id = await _raw_input(session, row) if row.raw else None
    # One mirror per record: an event carries one raw input, and its tally isolates this row.
    tally = MirrorTally()
    mirror = SqlAlchemyCoreMirror(
        session,
        MirrorEvent(
            actor_kind="system",
            source="system",
            idempotency_key=f"backfill:{run_id}:{spec.name}",
            raw_input_id=raw_input_id,
        ),
        tally=tally,
    )
    outcome = await spec.write(mirror, row)
    if row.removed and spec.remove is not None and outcome is not MirrorOutcome.SKIPPED:
        await spec.remove(mirror, row.key)
    _fold(result, spec.name, row.key, tally)


async def run_area(
    spec: AreaSpec,
    session: AsyncSession,
    *,
    mode: Mode,
    run_id: str,
    result: RunResult,
    from_batch: int = 1,
) -> None:
    read_at = (await session.execute(text("SELECT clock_timestamp()"))).scalar_one()
    rows = await spec.read(session)
    result.counts[f"{spec.name}:read"] += len(rows)
    batches = [rows[i : i + _BATCH_SIZE] for i in range(0, len(rows), _BATCH_SIZE)]
    for number, batch in enumerate(batches, start=1):
        if number < from_batch:
            continue
        for row in batch:
            await _move_row(session, spec, row, run_id=run_id, read_at=read_at, result=result)
        if mode == "write":
            await session.commit()
        _logger.info(
            "core backfill: %s batch %d/%d done (%d rows)",
            spec.name,
            number,
            len(batches),
            len(batch),
        )


async def run_copy(copy: CopySpec, session: AsyncSession, *, mode: Mode, result: RunResult) -> None:
    """Lists what the copy cannot place, then runs it; a failed statement stops the run."""

    def params(sql: str) -> dict[str, list[str]]:
        if ":mailboxes" not in sql:
            return {}
        return {"mailboxes": [m.lower() for m in get_settings().interactions_mailboxes.split()]}

    if copy.skipped is not None:
        rows = (await session.execute(text(copy.skipped), params(copy.skipped))).all()
        for key, reason in rows:
            _unplace(result, copy.name, str(key), str(reason))
    for number, statement in enumerate(copy.statements, start=1):
        added = (await session.execute(text(statement), params(statement))).scalar_one()
        result.counts[f"{copy.name}:step{number}:inserted"] += int(added)
    if mode == "write":
        await session.commit()
    _logger.info("core backfill: %s copied", copy.name)


async def _attio_entries(client: AttioClientProtocol, slug: str) -> AsyncIterator[AttioRecord]:
    offset = 0
    while True:
        response = await post_with_retry(
            client, f"/lists/{slug}/entries/query", {"limit": _ATTIO_PAGE, "offset": offset}
        )
        page = cast(list[AttioRecord], response.get("data", []))
        for entry in page:
            yield entry
        if len(page) < _ATTIO_PAGE:
            return
        offset += _ATTIO_PAGE


async def _scalar(session: AsyncSession, sql: str, **params: str | int | None) -> UUID | None:
    return (await session.execute(text(sql), params)).scalar_one_or_none()


def _parent_record_id(entry: AttioRecord) -> str:
    """The list API sends the parent as a bare id; some payloads wrap it in an object."""
    parent = cast(str | dict[str, str] | None, entry.get("parent_record_id"))
    if isinstance(parent, dict):
        return str(parent.get("record_id") or "")
    return str(parent or "")


async def run_search_lists(
    session: AsyncSession, client: AttioClientProtocol, *, result: RunResult
) -> None:
    """Fetches both Attio search lists read-only and writes core's prospect lists."""
    for slug, name in SEARCH_LISTS:
        info = await get_with_retry(client, f"/lists/{slug}")
        attio_list_id = str(info["data"]["id"]["list_id"])
        attributes = (await get_with_retry(client, f"/lists/{slug}/attributes"))["data"]
        criteria = [
            (str(a["api_slug"]), str(a["title"]))
            for a in attributes
            if a.get("type") == "select"
            and not a.get("is_multiselect")
            and a["api_slug"] not in _NOT_CRITERIA
        ]
        await session.execute(
            text(
                "INSERT INTO core.prospect_lists (attio_list_id, name, kind, looking_for) "
                "VALUES (:attio, :name, 'search', 'sellers') ON CONFLICT (attio_list_id) DO NOTHING"
            ),
            {"attio": attio_list_id, "name": name},
        )
        list_id = await _scalar(
            session, "SELECT id FROM core.prospect_lists WHERE attio_list_id = :a", a=attio_list_id
        )
        for position, (code, label) in enumerate(criteria, start=1):
            await session.execute(
                text(
                    "INSERT INTO core.prospect_list_criteria (list_id, code, label, "
                    "attio_attribute, position) VALUES (:list, :code, :label, :code, :pos) "
                    "ON CONFLICT (list_id, code) DO NOTHING"
                ),
                {"list": list_id, "code": code, "label": label, "pos": position},
            )
        result.counts[f"search_lists:{slug}:criteria"] += len(criteria)
        async for entry in _attio_entries(client, slug):
            await _move_list_entry(session, slug, list_id, entry, criteria, result)


async def _move_list_entry(
    session: AsyncSession,
    slug: str,
    list_id: UUID | None,
    entry: AttioRecord,
    criteria: list[tuple[str, str]],
    result: RunResult,
) -> None:
    entry_id = upsert.v.entry_id(entry)
    org_attio_id = _parent_record_id(entry)
    org_id = await _scalar(
        session, "SELECT id FROM core.organizations WHERE attio_record_id = :o", o=org_attio_id
    )
    seller_id = await _scalar(
        session,
        "SELECT id FROM core.seller_roles WHERE organization_id = :o AND removed_at IS NULL "
        "ORDER BY is_active DESC, created_at LIMIT 1",
        o=str(org_id) if org_id else None,
    )
    if org_id is None or seller_id is None:
        reason = "parent_missing:organization" if org_id is None else "role_missing:list_entry"
        _unplace(result, f"search_lists:{slug}", entry_id, reason)
        return
    values = upsert.v.vals(entry)
    raw_input_id = await _raw_input(session, SourceRow(key=entry_id, raw=entry))
    added_by = await _scalar(
        session,
        "SELECT id FROM core.users WHERE attio_workspace_member_id = :m",
        m=upsert.v.actor(values, "created_by"),
    )
    branch_count = upsert.v.number(values, "branch_count")
    evidence = upsert.v.first(values, "evidence")
    await session.execute(
        text(
            "INSERT INTO core.prospect_list_entries (list_id, list_looking_for, organization_id, "
            "seller_role_id, attio_entry_id, branch_count, evidence, added_by) VALUES (:list, "
            "'sellers', :org, :seller, :entry, :branches, :evidence, :added_by) "
            "ON CONFLICT DO NOTHING"
        ),
        {
            "list": list_id,
            "org": org_id,
            "seller": seller_id,
            "entry": entry_id,
            "branches": int(branch_count) if branch_count is not None else None,
            "evidence": str(evidence) if evidence is not None else None,
            "added_by": added_by,
        },
    )
    row_id = await _scalar(
        session, "SELECT id FROM core.prospect_list_entries WHERE attio_entry_id = :e", e=entry_id
    )
    if row_id is None:
        # Core keeps one live entry per company per list; this is a second Attio entry for it.
        _unplace(result, f"search_lists:{slug}", entry_id, "duplicate_list_entry")
        return
    await session.execute(
        text(
            "INSERT INTO audit.events (event_type, actor_kind, organization_id, source, summary, "
            "idempotency_key, raw_input_id) VALUES ('prospect_list_entry.synced', 'system', :org, "
            "'system', 'Search list entry from Attio', :key, :raw) "
            "ON CONFLICT (idempotency_key) DO NOTHING"
        ),
        {"org": org_id, "key": f"backfill:list_entry:{entry_id}", "raw": raw_input_id},
    )
    for code, _label in criteria:
        title = upsert.v.first(values, code)
        if title is None:
            continue
        answer = _ANSWERS.get(str(title).lower())
        if answer is None:
            # "Partial" has no core answer; it stays in the entry's raw input for review.
            _unplace(result, f"search_lists:{slug}", entry_id, f"unmapped_answer:{code}:{title}")
            continue
        await session.execute(
            text(
                "INSERT INTO core.prospect_list_answers (entry_id, list_id, criterion_code, "
                "answer) VALUES (:entry, :list, :code, :answer) ON CONFLICT DO NOTHING"
            ),
            {"entry": row_id, "list": list_id, "code": code, "answer": answer},
        )
    result.counts[f"search_lists:{slug}:entries"] += 1


async def run_backfill(
    session: AsyncSession,
    areas: dict[str, AreaSpec],
    *,
    selected: Sequence[str],
    mode: Mode,
    run_id: str,
    result: RunResult,
    from_batch: int = 1,
    client: AttioClientProtocol | None = None,
) -> None:
    """Runs the selected areas in dependency order.

    Report mode rolls back after each area, so its locks never outlive the area on a live
    database with the dual write on. `single_transaction` keeps one transaction instead,
    for the scratch restore, so later areas see the parents earlier areas would write.
    """
    try:
        for index, name in enumerate(a for a in ALL_AREAS if a in selected):
            if name in areas:
                await run_area(
                    areas[name],
                    session,
                    mode=mode,
                    run_id=run_id,
                    result=result,
                    from_batch=from_batch if index == 0 else 1,
                )
            elif name == "search_lists":
                if client is None:
                    raise ValueError("search_lists needs an Attio client")
                await run_search_lists(session, client, result=result)
                if mode == "write":
                    await session.commit()
            else:
                await run_copy(_COPY_BY_NAME[name], session, mode=mode, result=result)
            if mode == "report" and not result.single_transaction:
                await session.rollback()
    finally:
        if mode == "report":
            await session.rollback()


# -- output -------------------------------------------------------------------


def write_outputs(result: RunResult, out_dir: Path | None) -> None:
    summary = {
        "run_id": result.run_id,
        "mode": result.mode,
        "single_transaction": result.single_transaction,
        "counts": dict(result.counts),
    }
    _logger.info("core backfill summary %s", json.dumps(summary, sort_keys=True))
    for item in result.unplaced:
        _logger.info("core backfill unplaced %s", json.dumps(asdict(item)))
    if out_dir is None:
        return
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True))
    with (out_dir / "unplaced.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["area", "key", "reason", "proposed_action"])
        writer.writeheader()
        writer.writerows(asdict(item) for item in result.unplaced)


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("report", "write"), required=True)
    parser.add_argument("--areas", default="all", help="comma list, or 'all'")
    parser.add_argument("--from-batch", type=int, default=1)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--skip-gap-report", action="store_true")
    parser.add_argument(
        "--single-transaction",
        action="store_true",
        help="report mode on a scratch restore only: one transaction across all areas",
    )
    args = parser.parse_args(argv)
    if args.single_transaction and args.mode != "report":
        parser.error("--single-transaction applies to --mode report only")
    return args


async def run(argv: Sequence[str]) -> int:
    args = parse_args(argv)
    selected = ALL_AREAS if args.areas == "all" else tuple(a.strip() for a in args.areas.split(","))
    unknown = [a for a in selected if a not in ALL_AREAS]
    if unknown:
        _logger.error("core backfill: unknown areas %s", unknown)
        return 1
    import_all_models()
    result = RunResult(
        run_id=args.run_id or str(uuid4()),
        mode=args.mode,
        single_transaction=args.single_transaction,
    )
    client = AttioClient(get_attio_settings().api_key)
    exit_code = 0
    try:
        async with get_sessionmaker()() as session:
            await run_backfill(
                session,
                build_areas(client, result),
                selected=selected,
                mode=args.mode,
                run_id=result.run_id,
                result=result,
                from_batch=args.from_batch,
                client=client,
            )
    except BackfillAborted as exc:
        _logger.error("core backfill: stopped on a database error: %s", exc)
        exit_code = 1
    finally:
        await client.aclose()
        write_outputs(result, args.out)
    if exit_code == 0 and args.mode == "write" and not args.skip_gap_report:
        exit_code = 1 if await run_core_gap_report() != 0 else 0
    return exit_code


def main() -> None:
    configure_logging(get_settings().log_level)
    raise SystemExit(asyncio.run(run(sys.argv[1:])))


if __name__ == "__main__":
    main()
