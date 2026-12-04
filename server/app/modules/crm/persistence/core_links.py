"""Attio option titles resolved to `ref` codes, and the junction link sets they fill.

A title resolves through `ref.attio_option_map`, and for geographies also through the
country and region title columns. A title that does not resolve is left out and
counted, so an unseeded `ref` skips a link without skipping its parent row.
"""

import logging
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_logger = logging.getLogger("app.modules.crm.core_links")


@dataclass(frozen=True, kw_only=True)
class CodeSource:
    """The Attio attributes a title comes from, and the ref table its code belongs to."""

    attributes: tuple[str, ...]
    ref_table: str
    geography: bool = False
    # A single-select text attribute rather than a multiselect list.
    scalar: bool = False
    # Public keeps the titles as one comma-joined text column, not an array.
    comma_joined: bool = False


@dataclass(frozen=True, kw_only=True)
class LinkSpec:
    """One junction table of `ref` codes for a parent, and the public row it mirrors."""

    name: str
    source: CodeSource
    junction: str
    parent_column: str
    code_column: str
    core_table: str
    core_key: str
    public_table: str
    public_key: str


@dataclass(frozen=True, kw_only=True)
class LinkTitles:
    spec: LinkSpec
    titles: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class LinkPlan:
    spec: LinkSpec
    parent_id: UUID
    old: frozenset[str]
    new: frozenset[str]
    unresolved: int

    @property
    def changed(self) -> bool:
        return self.old != self.new


def _organization_link(
    name: str, ref_table: str, junction: str, code_column: str, *, geography: bool = False
) -> LinkSpec:
    return LinkSpec(
        name=name,
        source=CodeSource(attributes=(name,), ref_table=ref_table, geography=geography),
        junction=junction,
        parent_column="organization_id",
        code_column=code_column,
        core_table="core.organizations",
        core_key="attio_record_id",
        public_table="organizations",
        public_key="attio_id",
    )


ORGANIZATION_TYPE = _organization_link(
    "type", "ref.organization_types", "core.organization_types", "type_code"
)
ORGANIZATION_SECTOR_FOCUS = _organization_link(
    "sector_focus", "ref.sectors", "core.organization_sector_focus", "sector_code"
)
ORGANIZATION_STAGE_FOCUS = _organization_link(
    "stage_focus", "ref.investment_stages", "core.organization_stage_focus", "stage_code"
)
ORGANIZATION_GEOGRAPHIC_FOCUS = _organization_link(
    "geographic_focus",
    "ref.geographies",
    "core.organization_geographic_focus",
    "geography_code",
    geography=True,
)
ORGANIZATION_CATEGORIES = _organization_link(
    "categories", "ref.categories", "core.organization_categories", "category_code"
)
BUYER_ROLE_GEOGRAPHIES = LinkSpec(
    name="target_geographies",
    source=CodeSource(
        attributes=("target_region", "target_country"), ref_table="ref.geographies", geography=True
    ),
    junction="core.buyer_role_geographies",
    parent_column="buyer_role_id",
    code_column="geography_code",
    core_table="core.buyer_roles",
    core_key="attio_entry_id",
    public_table="buyer_roles",
    public_key="legacy_entry_id",
)
SELLER_ROLE_SECTORS = LinkSpec(
    name="sector",
    source=CodeSource(attributes=("sector",), ref_table="ref.sectors"),
    junction="core.seller_role_sectors",
    parent_column="seller_role_id",
    code_column="sector_code",
    core_table="core.seller_roles",
    core_key="attio_entry_id",
    public_table="seller_roles",
    public_key="legacy_entry_id",
)
PERSON_ROLES = LinkSpec(
    name="role",
    source=CodeSource(attributes=("role",), ref_table="ref.person_roles", comma_joined=True),
    junction="core.person_roles",
    parent_column="person_id",
    code_column="role_code",
    core_table="core.people",
    core_key="attio_record_id",
    public_table="person",
    public_key="attio_id",
)
CORE_LINKS = (
    ORGANIZATION_TYPE,
    ORGANIZATION_SECTOR_FOCUS,
    ORGANIZATION_STAGE_FOCUS,
    ORGANIZATION_GEOGRAPHIC_FOCUS,
    ORGANIZATION_CATEGORIES,
    BUYER_ROLE_GEOGRAPHIES,
    SELLER_ROLE_SECTORS,
    PERSON_ROLES,
)
# The buyer role's single sector code, a column on core.buyer_roles rather than a junction.
BUYER_TARGET_SECTOR = CodeSource(
    attributes=("target_vertical",), ref_table="ref.sectors", scalar=True
)


def _resolve_sql(source: CodeSource) -> str:
    attributes = "CAST(:attributes AS text[])"
    option = (
        f"SELECT m.ref_code FROM ref.attio_option_map m "
        f"JOIN {source.ref_table} r ON r.code = m.ref_code "
        f"WHERE m.ref_table = :ref_table AND m.attio_attribute = ANY({attributes}) "
        f"AND m.attio_option_title = t.title "
        f"ORDER BY array_position({attributes}, m.attio_attribute) LIMIT 1"
    )
    candidates = [option]
    if source.geography:
        candidates.append(
            "SELECT g.code FROM ref.countries c JOIN ref.geographies g "
            "ON g.kind = 'country' AND g.country_code = c.code "
            "WHERE c.attio_option_title = t.title LIMIT 1"
        )
        candidates.append(
            "SELECT g.code FROM ref.regions rg JOIN ref.geographies g "
            "ON g.kind = 'region' AND g.region_code = rg.code "
            "WHERE rg.attio_option_title = t.title LIMIT 1"
        )
    coalesced = ", ".join(f"({candidate})" for candidate in candidates)
    return (
        f"SELECT t.title, COALESCE({coalesced}) AS code "
        "FROM unnest(CAST(:titles AS text[])) AS t(title)"
    )


async def resolve_codes(
    session: AsyncSession, source: CodeSource, titles: Sequence[str]
) -> dict[str, str | None]:
    """Each title's ref code, or None while `ref` does not map it."""
    if not titles:
        return {}
    rows = (
        await session.execute(
            text(_resolve_sql(source)),
            {
                "titles": list(titles),
                "attributes": list(source.attributes),
                "ref_table": source.ref_table,
            },
        )
    ).all()
    return {str(row.title): row.code for row in rows}


async def _current_codes(session: AsyncSession, spec: LinkSpec, parent_id: UUID) -> frozenset[str]:
    rows = await session.execute(
        text(
            f"SELECT {spec.code_column} FROM {spec.junction} "  # noqa: S608
            f"WHERE {spec.parent_column} = :parent"
        ),
        {"parent": parent_id},
    )
    return frozenset(str(row[0]) for row in rows)


async def plan_links(
    session: AsyncSession, links: Sequence[LinkTitles], parent_id: UUID
) -> tuple[LinkPlan, ...]:
    plans: list[LinkPlan] = []
    for link in links:
        codes = await resolve_codes(session, link.spec.source, link.titles)
        unresolved = sorted(title for title, code in codes.items() if code is None)
        if unresolved:
            _logger.debug("core link %s: no ref code for %s", link.spec.name, unresolved)
        plans.append(
            LinkPlan(
                spec=link.spec,
                parent_id=parent_id,
                old=await _current_codes(session, link.spec, parent_id),
                new=frozenset(code for code in codes.values() if code is not None),
                unresolved=len(unresolved),
            )
        )
    return tuple(plans)


async def apply_links(session: AsyncSession, plans: Sequence[LinkPlan], *, event_id: UUID) -> None:
    """Replaces each changed link set and records it on the parent under the parent's event."""
    for plan in plans:
        if not plan.changed:
            continue
        spec = plan.spec
        codes = sorted(plan.new)
        params = {"parent": plan.parent_id, "codes": codes}
        await session.execute(
            text(
                f"DELETE FROM {spec.junction} WHERE {spec.parent_column} = :parent "  # noqa: S608
                f"AND {spec.code_column} <> ALL(CAST(:codes AS text[]))"
            ),
            params,
        )
        await session.execute(
            text(
                f"INSERT INTO {spec.junction} ({spec.parent_column}, {spec.code_column}) "  # noqa: S608
                "SELECT :parent, c FROM unnest(CAST(:codes AS text[])) AS c ON CONFLICT DO NOTHING"
            ),
            params,
        )
        # Junction rows have no trigger, so the parent records the change, sorted and comma-joined.
        await session.execute(
            text(
                "INSERT INTO audit.record_changes "
                "(event_id, table_name, record_id, field_code, old_value, new_value) "
                "VALUES (:event_id, :table_name, :record_id, :field_code, :old, :new) "
                "ON CONFLICT DO NOTHING"
            ),
            {
                "event_id": event_id,
                "table_name": spec.core_table,
                "record_id": plan.parent_id,
                "field_code": spec.name,
                "old": ",".join(sorted(plan.old)),
                "new": ",".join(codes),
            },
        )


async def junction_codes(session: AsyncSession, spec: LinkSpec) -> dict[str, frozenset[str]]:
    """Core link codes per live parent, keyed on the parent's Attio id."""
    rows = (
        await session.execute(
            text(
                f"SELECT p.{spec.core_key}, j.{spec.code_column} "  # noqa: S608
                f"FROM {spec.junction} j JOIN {spec.core_table} p ON p.id = j.{spec.parent_column} "
                f"WHERE p.removed_at IS NULL AND p.{spec.core_key} IS NOT NULL"
            )
        )
    ).all()
    grouped: defaultdict[str, set[str]] = defaultdict(set)
    for key, code in rows:
        grouped[str(key)].add(str(code))
    return {key: frozenset(codes) for key, codes in grouped.items()}
