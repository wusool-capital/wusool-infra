"""Nightly alarm for the dual-write mirror: compares live public rows with their
`core` rows and prints a JSON report. Exits non-zero when the unexpected gaps
exceed `CORE_GAP_THRESHOLD`.

A deal the core schema cannot hold yet, because `ref` is unseeded, is reported
as `expected_missing` and is not counted against the threshold.
"""

import asyncio
import logging
import sys
from collections.abc import Sequence
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ddl_commands.config import get_settings
from app.modules.ddl_commands.persistence.core_projection import (
    normalised_email,
    registrable_domain,
)
from app.modules.ddl_commands.persistence.database import get_sessionmaker
from app.modules.utilities.domain.logging import configure_logging

_logger = logging.getLogger("app.modules.ddl_commands.core_gap_report")
_SAMPLE_SIZE = 5


class EntityGap(BaseModel):
    model_config = ConfigDict(frozen=True)

    entity: str
    public_live: int
    missing_in_core: int
    expected_missing: int
    orphan_in_core: int
    removed_mismatch: int
    field_mismatch: int
    sample_keys: tuple[str, ...]

    @property
    def unexpected(self) -> int:
        return (
            self.missing_in_core + self.orphan_in_core + self.removed_mismatch + self.field_mismatch
        )


class GapReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    generated_at: datetime
    threshold: int
    unexpected_total: int
    passed: bool
    entities: tuple[EntityGap, ...]


class _Snapshot(BaseModel):
    """One row on either side, keyed on its Attio id. `fields` are the shared columns to compare."""

    model_config = ConfigDict(frozen=True)

    removed: bool
    fields: tuple[str | None, ...]


type _Snapshots = dict[str, _Snapshot]
type _Cell = str | bool | None


def _keyed(rows: Sequence[Sequence[_Cell]]) -> _Snapshots:
    return {str(r[0]): _Snapshot(removed=bool(r[1]), fields=_text_fields(r[2:])) for r in rows}


def _text_fields(values: Sequence[_Cell]) -> tuple[str | None, ...]:
    return tuple(None if v is None else str(v).strip() for v in values)


async def _public_organizations(session: AsyncSession) -> _Snapshots:
    rows = (
        await session.execute(
            text("SELECT attio_id, removed_at IS NOT NULL, name, domains FROM organizations")
        )
    ).all()
    return {
        str(r[0]): _Snapshot(
            removed=bool(r[1]),
            fields=(str(r[2]).strip(), registrable_domain(r[3][0]) if r[3] else None),
        )
        for r in rows
    }


async def _core_organizations(session: AsyncSession) -> _Snapshots:
    rows = (
        await session.execute(
            text(
                "SELECT o.attio_record_id, o.removed_at IS NOT NULL, o.name, "
                "(SELECT d.domain::text FROM core.organization_domains d "
                " WHERE d.organization_id = o.id AND d.is_primary) "
                "FROM core.organizations o WHERE o.attio_record_id IS NOT NULL"
            )
        )
    ).all()
    return _keyed(rows)


async def _public_people(session: AsyncSession) -> _Snapshots:
    rows = (
        await session.execute(
            text("SELECT attio_id, removed_at IS NOT NULL, name, email FROM person")
        )
    ).all()
    return {
        str(r[0]): _Snapshot(
            removed=bool(r[1]),
            fields=(str(r[2]).strip(), normalised_email(r[3][0]) if r[3] else None),
        )
        for r in rows
    }


async def _core_people(session: AsyncSession) -> _Snapshots:
    rows = (
        await session.execute(
            text(
                "SELECT p.attio_record_id, p.removed_at IS NOT NULL, p.full_name, "
                "(SELECT e.email::text FROM core.person_emails e "
                " WHERE e.person_id = p.id AND e.is_primary) "
                "FROM core.people p WHERE p.attio_record_id IS NOT NULL"
            )
        )
    ).all()
    return _keyed(rows)


async def _roles(
    session: AsyncSession, table: str, key: str, core_table: str, core_key: str
) -> tuple[_Snapshots, _Snapshots]:
    public = (
        await session.execute(
            text(
                f"SELECT {key}, removed_at IS NOT NULL, is_active "  # noqa: S608
                f"FROM {table} WHERE {key} IS NOT NULL"
            )
        )
    ).all()
    core = (
        await session.execute(
            text(
                f"SELECT {core_key}, removed_at IS NOT NULL, is_active "  # noqa: S608
                f"FROM core.{core_table} WHERE {core_key} IS NOT NULL"
            )
        )
    ).all()
    return _keyed(public), _keyed(core)


async def _notes(session: AsyncSession) -> tuple[_Snapshots, _Snapshots]:
    public = (
        await session.execute(
            text(
                "SELECT attio_id, removed_at IS NOT NULL, content FROM notes "
                "WHERE attio_id IS NOT NULL"
            )
        )
    ).all()
    core = (
        await session.execute(
            text(
                "SELECT attio_record_id, removed_at IS NOT NULL, content FROM core.notes "
                "WHERE attio_record_id IS NOT NULL"
            )
        )
    ).all()
    return _keyed(public), _keyed(core)


# Mirrors the dual write: Deal Owner, else the workspace member who created the deal.
_DEALS_WITHOUT_OWNER = text(
    """
    SELECT d.attio_id FROM deals d
    WHERE d.removed_at IS NULL AND NOT EXISTS (
      SELECT 1 FROM core.users u
      WHERE u.attio_workspace_member_id = COALESCE(
        d.owner_attio_id,
        CASE WHEN d.raw_attio #>> '{values,created_by,0,referenced_actor_type}' = 'workspace-member'
             THEN d.raw_attio #>> '{values,created_by,0,referenced_actor_id}' END))
    """
)


async def _deals(session: AsyncSession) -> tuple[_Snapshots, _Snapshots, set[str]]:
    """Also returns the keys of live deals core cannot hold yet: an unmapped stage, or no
    owner (neither Deal Owner nor the creating member is a known user)."""
    public_rows = (
        await session.execute(
            text("SELECT attio_id, removed_at IS NOT NULL, name, stage FROM deals")
        )
    ).all()
    resolvable = {
        str(r[0])
        for r in await session.execute(
            text(
                "SELECT m.attio_stage_title FROM ref.attio_stage_map m "
                "JOIN ref.mandate_stages s ON s.code = m.stage_code"
            )
        )
    }
    public = {
        str(r[0]): _Snapshot(removed=bool(r[1]), fields=_text_fields(r[2:3])) for r in public_rows
    }
    unresolved = {str(r[0]) for r in public_rows if not r[1] and r[3] not in resolvable}
    unresolved |= {str(r[0]) for r in await session.execute(_DEALS_WITHOUT_OWNER)}
    core = (
        await session.execute(
            text(
                "SELECT attio_record_id, removed_at IS NOT NULL, name FROM core.mandates "
                "WHERE attio_record_id IS NOT NULL"
            )
        )
    ).all()
    return public, _keyed(core), unresolved


async def _users(session: AsyncSession) -> tuple[_Snapshots, _Snapshots]:
    public_rows = (await session.execute(text("SELECT attio_id, name, email FROM users"))).all()
    core_rows = (
        await session.execute(
            text(
                "SELECT attio_workspace_member_id, full_name, email::text FROM core.users "
                "WHERE attio_workspace_member_id IS NOT NULL"
            )
        )
    ).all()
    public = {
        str(r[0]): _Snapshot(
            removed=False, fields=(str(r[1]).strip(), normalised_email(r[2]) if r[2] else None)
        )
        for r in public_rows
    }
    core = {str(r[0]): _Snapshot(removed=False, fields=_text_fields(r[1:])) for r in core_rows}
    return public, core


def _compare(entity: str, public: _Snapshots, core: _Snapshots, expected: set[str]) -> EntityGap:
    live = {k for k, p in public.items() if not p.removed}
    missing = sorted(k for k in live if k not in core)
    expected_missing = [k for k in missing if k in expected]
    unexpected_missing = [k for k in missing if k not in expected]
    orphans = sorted(k for k in core if k not in public)
    shared = sorted(public.keys() & core.keys())
    removed_mismatch = [k for k in shared if public[k].removed != core[k].removed]
    field_mismatch = [
        k for k in shared if not public[k].removed and public[k].fields != core[k].fields
    ]
    samples = (unexpected_missing + orphans + removed_mismatch + field_mismatch)[:_SAMPLE_SIZE]
    return EntityGap(
        entity=entity,
        public_live=len(live),
        missing_in_core=len(unexpected_missing),
        expected_missing=len(expected_missing),
        orphan_in_core=len(orphans),
        removed_mismatch=len(removed_mismatch),
        field_mismatch=len(field_mismatch),
        sample_keys=tuple(samples),
    )


async def build_report(session: AsyncSession, threshold: int) -> GapReport:
    org_public, org_core = await _public_organizations(session), await _core_organizations(session)
    person_public, person_core = await _public_people(session), await _core_people(session)
    buyer_public, buyer_core = await _roles(
        session, "buyer_roles", "legacy_entry_id", "buyer_roles", "attio_entry_id"
    )
    seller_public, seller_core = await _roles(
        session, "seller_roles", "legacy_entry_id", "seller_roles", "attio_entry_id"
    )
    note_public, note_core = await _notes(session)
    deal_public, deal_core, unresolved = await _deals(session)
    user_public, user_core = await _users(session)

    entities = (
        _compare("organizations", org_public, org_core, set()),
        _compare("person", person_public, person_core, set()),
        _compare("buyer_roles", buyer_public, buyer_core, set()),
        _compare("seller_roles", seller_public, seller_core, set()),
        _compare("notes", note_public, note_core, set()),
        _compare("deals", deal_public, deal_core, unresolved),
        _compare("users", user_public, user_core, set()),
    )
    unexpected_total = sum(e.unexpected for e in entities)
    return GapReport(
        generated_at=datetime.now(UTC),
        threshold=threshold,
        unexpected_total=unexpected_total,
        passed=unexpected_total <= threshold,
        entities=entities,
    )


async def run_report() -> int:
    """Prints the report as JSON and returns the process exit code."""
    threshold = get_settings().core_gap_threshold
    async with get_sessionmaker()() as session:
        report = await build_report(session, threshold)
    sys.stdout.write(report.model_dump_json(indent=2) + "\n")
    if not report.passed:
        _logger.error(
            "core gap report: %d unexpected gaps exceed threshold %d",
            report.unexpected_total,
            threshold,
        )
    return 0 if report.passed else 1


def main() -> None:
    configure_logging(get_settings().log_level)
    sys.exit(asyncio.run(run_report()))


if __name__ == "__main__":
    main()
