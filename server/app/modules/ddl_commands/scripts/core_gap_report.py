"""Nightly alarm for the dual-write mirror: compares live public rows with their
`core` rows and prints a JSON report. Exits non-zero when the unexpected gaps
exceed `CORE_GAP_THRESHOLD`.

A gap the mirror makes on purpose is listed as expected and not counted: a deal with
an unmapped stage, no owner or no client role; an inactive duplicate role, or one whose
organization already holds core's single seller role; an organization whose domain
another organization already owns.
"""

import asyncio
import logging
import sys
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.crm import (
    BUYER_TARGET_SECTOR,
    CORE_LINKS,
    CodeSource,
    LinkSpec,
    junction_codes,
    resolve_codes,
)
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
    expected_field_mismatch: int = 0
    sample_keys: tuple[str, ...]

    @property
    def unexpected(self) -> int:
        return (
            self.missing_in_core + self.orphan_in_core + self.removed_mismatch + self.field_mismatch
        )


class LinkSample(BaseModel):
    """One mismatched parent's codes on each side, so the cause shows in the report."""

    model_config = ConfigDict(frozen=True)

    key: str
    public: tuple[str, ...]
    core: tuple[str, ...]


class LinkGap(BaseModel):
    """Live parents whose link codes, resolved through `ref`, differ between public and core.
    Titles `ref` cannot map yet are counted apart: they are expected, not gaps."""

    model_config = ConfigDict(frozen=True)

    entity: str
    parents: int
    mismatched: int
    unresolved_titles: int
    sample_keys: tuple[str, ...]
    samples: tuple[LinkSample, ...] = ()

    @property
    def unexpected(self) -> int:
        return self.mismatched


class GapReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    generated_at: datetime
    threshold: int
    unexpected_total: int
    passed: bool
    entities: tuple[EntityGap, ...]
    links: tuple[LinkGap, ...]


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


async def _domains_held_elsewhere(session: AsyncSession, public: _Snapshots) -> set[str]:
    """Organizations whose primary domain core gives another organization: the mirror
    drops a domain someone else holds, so the field differs on purpose."""
    owners = {
        str(domain): str(owner)
        for domain, owner in await session.execute(
            text(
                "SELECT d.domain::text, o.attio_record_id FROM core.organization_domains d "
                "JOIN core.organizations o ON o.id = d.organization_id "
                "WHERE o.attio_record_id IS NOT NULL"
            )
        )
    }
    return {
        key
        for key, snapshot in public.items()
        if (domain := snapshot.fields[1]) is not None and owners.get(domain, key) != key
    }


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


async def _roles_core_refuses(session: AsyncSession, table: str) -> set[str]:
    """Live public roles the mirror leaves out: inactive duplicates, roles whose organization
    is not in core (counted there), and for sellers a second role on one organization."""
    second_seller = (
        " OR EXISTS (SELECT 1 FROM core.seller_roles c JOIN core.organizations o "
        "ON o.id = c.organization_id WHERE o.attio_record_id = r.org_attio_id "
        "AND c.removed_at IS NULL AND c.attio_entry_id IS DISTINCT FROM r.legacy_entry_id)"
        if table == "seller_roles"
        else ""
    )
    rows = await session.execute(
        text(
            f"SELECT r.legacy_entry_id FROM {table} r "  # noqa: S608
            "WHERE r.removed_at IS NULL AND r.legacy_entry_id IS NOT NULL "
            "AND (r.is_active IS FALSE "
            "OR NOT EXISTS (SELECT 1 FROM core.organizations o "
            "WHERE o.attio_record_id = r.org_attio_id AND o.removed_at IS NULL)"
            f"{second_seller})"
        )
    )
    return {str(row[0]) for row in rows}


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


# Mirrors `project_mandate`: a deal naming both a buyer and a seller is a pairing.
_IS_PAIR = (
    "jsonb_array_length(COALESCE(d.raw_attio -> 'values' -> 'buyer_id', '[]'::jsonb)) > 0 "
    "AND jsonb_array_length(COALESCE(d.raw_attio -> 'values' -> 'seller_id', '[]'::jsonb)) > 0"
)

# Mirrors the dual write: Deal Owner, else the workspace member who created the deal.
_DEALS_WITHOUT_OWNER = text(
    """
    SELECT d.attio_id FROM deals d
    WHERE d.removed_at IS NULL AND NOT ("""
    + _IS_PAIR
    + """) AND NOT EXISTS (
      SELECT 1 FROM core.users u
      WHERE u.attio_workspace_member_id = COALESCE(
        d.owner_attio_id,
        CASE WHEN d.raw_attio #>> '{values,created_by,0,referenced_actor_type}' = 'workspace-member'
             THEN d.raw_attio #>> '{values,created_by,0,referenced_actor_id}' END))
    """
)


_SELLER = "d.raw_attio #>> '{values,seller_id,0,target_record_id}'"
_BUYER = "d.raw_attio #>> '{values,buyer_id,0,target_record_id}'"
_LIVE_ROLE = (
    "EXISTS (SELECT 1 FROM core.{table} r JOIN core.organizations o "
    "ON o.id = r.organization_id WHERE o.attio_record_id = {key} AND r.removed_at IS NULL)"
)

# Mirrors `_mandate_client` and `upsert_pair_deal`: the client's live role must be in core.
_DEALS_WITHOUT_CLIENT = text(
    f"""
    SELECT d.attio_id FROM deals d WHERE d.removed_at IS NULL AND (
      ({_SELLER}) IS NULL AND ({_BUYER}) IS NULL
      OR ({_SELLER}) IS NOT NULL AND NOT {_LIVE_ROLE.format(table="seller_roles", key=_SELLER)}
      OR ({_SELLER}) IS NULL AND ({_BUYER}) IS NOT NULL
         AND NOT {_LIVE_ROLE.format(table="buyer_roles", key=_BUYER)}
         AND NOT EXISTS (SELECT 1 FROM core.people p WHERE p.attio_record_id = {_BUYER}))
    """  # noqa: S608
)


async def _deals(session: AsyncSession) -> tuple[_Snapshots, _Snapshots, set[str]]:
    """Also returns the keys of live deals core cannot hold yet: an unmapped stage, no
    owner (neither Deal Owner nor the creating member is a known user), or no client role."""
    public_rows = (
        await session.execute(
            text(  # noqa: S608
                f"SELECT d.attio_id, d.removed_at IS NOT NULL, d.name, d.stage, {_IS_PAIR} "
                "FROM deals d"
            )
        )
    ).all()
    resolvable = {
        str(r[0])
        for r in await session.execute(
            text(
                # A status-only title resolves too: the deal keeps its last real stage.
                "SELECT m.attio_stage_title FROM ref.attio_stage_map m "
                "LEFT JOIN ref.mandate_stages s ON s.code = m.stage_code "
                "WHERE s.code IS NOT NULL OR (m.stage_code IS NULL AND m.status_code IS NOT NULL)"
            )
        )
    }
    # A pairing is a counterparty in core, which has no name to compare.
    public = {
        str(r[0]): _Snapshot(removed=bool(r[1]), fields=() if r[4] else _text_fields(r[2:3]))
        for r in public_rows
    }
    unresolved = {str(r[0]) for r in public_rows if not r[1] and r[3] not in resolvable}
    unresolved |= {str(r[0]) for r in await session.execute(_DEALS_WITHOUT_OWNER)}
    unresolved |= {str(r[0]) for r in await session.execute(_DEALS_WITHOUT_CLIENT)}
    core = (
        await session.execute(
            text(
                "SELECT attio_record_id, removed_at IS NOT NULL, name FROM core.mandates "
                "WHERE attio_record_id IS NOT NULL"
            )
        )
    ).all()
    pairs = (
        await session.execute(
            text(
                "SELECT attio_pair_deal_record_id, removed_at IS NOT NULL FROM core.counterparties "
                "WHERE attio_pair_deal_record_id IS NOT NULL"
            )
        )
    ).all()
    # A pairing's retired mandate row stays behind; its counterparty is what counts.
    return public, {**_keyed(core), **_keyed(pairs)}, unresolved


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


type _Codes = dict[str, frozenset[str]]
type _Comparison = tuple[_Codes, _Codes, int]


def _public_expression(attribute: str, scalar: bool) -> str:
    return f"ARRAY[{attribute}]" if scalar else attribute


def _cell_titles(cell: Sequence[str | None] | str | None, source: CodeSource) -> list[str]:
    """Titles in one public cell; comma-joined text splits on ', ' as public writes it."""
    if not cell:
        return []
    if source.comma_joined:
        return str(cell).split(", ")
    return [title for title in cell if title is not None]


async def _live_keys(session: AsyncSession, table: str, key: str) -> set[str]:
    rows = await session.execute(
        text(
            f"SELECT {key} FROM {table} "  # noqa: S608
            f"WHERE removed_at IS NULL AND {key} IS NOT NULL"
        )
    )
    return {str(row[0]) for row in rows}


async def _public_codes(
    session: AsyncSession, table: str, key: str, source: CodeSource
) -> tuple[_Codes, int]:
    """Each live public parent's resolvable codes, and how many of its titles `ref` cannot map."""
    exprs = ", ".join(_public_expression(a, source.scalar) for a in source.attributes)
    rows = (
        await session.execute(
            text(
                f"SELECT {key}, {exprs} FROM {table} "  # noqa: S608
                f"WHERE removed_at IS NULL AND {key} IS NOT NULL"
            )
        )
    ).all()
    titles: defaultdict[str, set[str]] = defaultdict(set)
    for row in rows:
        for cell in row[1:]:
            titles[str(row[0])].update(_cell_titles(cell, source))
    every = sorted({title for group in titles.values() for title in group})
    codes = await resolve_codes(session, source, every)
    implied = {
        parent: frozenset(code for t in group if (code := codes[t]) is not None)
        for parent, group in titles.items()
    }
    unresolved = sum(1 for group in titles.values() for t in group if codes[t] is None)
    return implied, unresolved


async def _spec_comparison(session: AsyncSession, spec: LinkSpec) -> _Comparison:
    implied, unresolved = await _public_codes(
        session, spec.public_table, spec.public_key, spec.source
    )
    return implied, await junction_codes(session, spec), unresolved


async def _buyer_sector_comparison(session: AsyncSession) -> _Comparison:
    implied, unresolved = await _public_codes(
        session, "buyer_roles", "legacy_entry_id", BUYER_TARGET_SECTOR
    )
    rows = (
        await session.execute(
            text(
                "SELECT attio_entry_id, target_sector_code FROM core.buyer_roles "
                "WHERE removed_at IS NULL AND attio_entry_id IS NOT NULL "
                "AND target_sector_code IS NOT NULL"
            )
        )
    ).all()
    actual = {str(key): frozenset({str(code)}) for key, code in rows}
    return implied, actual, unresolved


async def _link_gap(
    session: AsyncSession, table: str, comparisons: list[_Comparison], spec: LinkSpec
) -> LinkGap:
    public_live = await _live_keys(session, spec.public_table, spec.public_key)
    core_live = await _live_keys(session, spec.core_table, spec.core_key)
    common = public_live & core_live
    mismatched = sorted(
        key
        for key in common
        if any(
            implied.get(key, frozenset()) != actual.get(key, frozenset())
            for implied, actual, _ in comparisons
        )
    )
    samples = tuple(
        LinkSample(
            key=key,
            public=tuple(
                sorted(set().union(*(i.get(key, frozenset()) for i, _, _ in comparisons)))
            ),
            core=tuple(sorted(set().union(*(a.get(key, frozenset()) for _, a, _ in comparisons)))),
        )
        for key in mismatched[:_SAMPLE_SIZE]
    )
    return LinkGap(
        entity=table,
        parents=len(common),
        mismatched=len(mismatched),
        unresolved_titles=sum(unresolved for _, _, unresolved in comparisons),
        sample_keys=tuple(mismatched[:_SAMPLE_SIZE]),
        samples=samples,
    )


async def _link_gaps(session: AsyncSession) -> tuple[LinkGap, ...]:
    gaps: list[LinkGap] = []
    for table in ("organizations", "buyer_roles", "seller_roles", "person"):
        specs = [spec for spec in CORE_LINKS if spec.public_table == table]
        comparisons = [await _spec_comparison(session, spec) for spec in specs]
        if table == "buyer_roles":
            comparisons.append(await _buyer_sector_comparison(session))
        gaps.append(await _link_gap(session, table, comparisons, specs[0]))
    return tuple(gaps)


def _compare(
    entity: str,
    public: _Snapshots,
    core: _Snapshots,
    expected: set[str],
    expected_fields: frozenset[str] = frozenset(),
) -> EntityGap:
    live = {k for k, p in public.items() if not p.removed}
    missing = sorted(k for k in live if k not in core)
    expected_missing = [k for k in missing if k in expected]
    unexpected_missing = [k for k in missing if k not in expected]
    orphans = sorted(k for k in core if k not in public)
    shared = sorted(public.keys() & core.keys())
    removed_mismatch = [k for k in shared if public[k].removed != core[k].removed]
    differing = [k for k in shared if not public[k].removed and public[k].fields != core[k].fields]
    field_mismatch = [k for k in differing if k not in expected_fields]
    samples = (unexpected_missing + orphans + removed_mismatch + field_mismatch)[:_SAMPLE_SIZE]
    return EntityGap(
        entity=entity,
        public_live=len(live),
        missing_in_core=len(unexpected_missing),
        expected_missing=len(expected_missing),
        orphan_in_core=len(orphans),
        removed_mismatch=len(removed_mismatch),
        field_mismatch=len(field_mismatch),
        expected_field_mismatch=len(differing) - len(field_mismatch),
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
    links = await _link_gaps(session)
    held_elsewhere = frozenset(await _domains_held_elsewhere(session, org_public))
    buyers_refused = await _roles_core_refuses(session, "buyer_roles")
    sellers_refused = await _roles_core_refuses(session, "seller_roles")

    entities = (
        _compare("organizations", org_public, org_core, set(), held_elsewhere),
        _compare("person", person_public, person_core, set()),
        _compare("buyer_roles", buyer_public, buyer_core, buyers_refused),
        _compare("seller_roles", seller_public, seller_core, sellers_refused),
        _compare("notes", note_public, note_core, set()),
        _compare("deals", deal_public, deal_core, unresolved),
        _compare("users", user_public, user_core, set()),
    )
    unexpected_total = sum(e.unexpected for e in entities) + sum(g.unexpected for g in links)
    return GapReport(
        generated_at=datetime.now(UTC),
        threshold=threshold,
        unexpected_total=unexpected_total,
        passed=unexpected_total <= threshold,
        entities=entities,
        links=links,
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
