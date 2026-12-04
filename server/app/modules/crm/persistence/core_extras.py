"""Role fields that only the core tables hold: a buyer's do-not-contact flag and
company type, and a seller's latest note. Joined on the Attio entry id, which the
dual write stores as `core.*_roles.attio_entry_id`; a role with no core row keeps
its `public` defaults."""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class BuyerExtras:
    do_not_contact: bool
    type: str | None


_BUYER_EXTRAS = text(
    """
    SELECT br.attio_entry_id, br.do_not_contact,
           (SELECT string_agg(rt.label, ', ' ORDER BY rt.label)
              FROM core.organization_types ot
              JOIN ref.organization_types rt ON rt.code = ot.type_code
             WHERE ot.organization_id = br.organization_id) AS type
      FROM core.buyer_roles br
     WHERE br.removed_at IS NULL AND br.attio_entry_id = ANY(:keys)
    """
)

_SELLER_NOTES = text(
    """
    SELECT DISTINCT ON (sr.attio_entry_id) sr.attio_entry_id, n.content
      FROM core.seller_roles sr
      JOIN core.notes n ON n.seller_role_id = sr.id AND n.removed_at IS NULL
     WHERE sr.removed_at IS NULL AND sr.attio_entry_id = ANY(:keys)
     ORDER BY sr.attio_entry_id, n.noted_at DESC
    """
)


def _keys(entry_ids: Sequence[str | None]) -> list[str]:
    return [key for key in entry_ids if key]


async def buyer_extras(
    session: AsyncSession, entry_ids: Sequence[str | None]
) -> dict[str, BuyerExtras]:
    keys = _keys(entry_ids)
    if not keys:
        return {}
    rows = await session.execute(_BUYER_EXTRAS, {"keys": keys})
    return {key: BuyerExtras(bool(dnc), kind) for key, dnc, kind in rows.tuples()}


async def seller_notes(session: AsyncSession, entry_ids: Sequence[str | None]) -> dict[str, str]:
    keys = _keys(entry_ids)
    if not keys:
        return {}
    rows = await session.execute(_SELLER_NOTES, {"keys": keys})
    return {key: content for key, content in rows.tuples()}
