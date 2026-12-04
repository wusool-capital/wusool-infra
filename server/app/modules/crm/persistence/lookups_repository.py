"""Organizations and people for the look-ups, from the existing tables.

Only live rows are listed, ordered by name then id, which keeps the keyset cursor stable.
"""

import base64
import json

from sqlalchemy import ColumnElement, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import InstrumentedAttribute

from app.models import Organization
from app.models import Person as PersonRow
from app.modules.crm.domain.lookups import (
    OrganizationHit,
    OrganizationsPage,
    PeoplePage,
    PersonHit,
)
from app.modules.crm.domain.roles import InvalidCursorError


def _encode_cursor(name: str, row_id: str) -> str:
    payload = json.dumps({"n": name, "i": row_id}).encode()
    return base64.urlsafe_b64encode(payload).decode()


def _decode_cursor(cursor: str) -> tuple[str, str]:
    try:
        payload = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return str(payload["n"]), str(payload["i"])
    except (ValueError, KeyError, TypeError) as exc:
        raise InvalidCursorError(cursor) from exc


def _words_match(text: str, name: InstrumentedAttribute[str]) -> list[ColumnElement[bool]]:
    return [name.icontains(word, autoescape=True) for word in text.split()]


class PostgresLookupsRepository:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self._sessionmaker = sessionmaker

    async def organizations(self, text: str, cursor: str | None, limit: int) -> OrganizationsPage:
        stmt = select(Organization).where(
            Organization.removed_at.is_(None), *_words_match(text, Organization.name)
        )
        if cursor is not None:
            name, org_id = _decode_cursor(cursor)
            stmt = stmt.where(tuple_(Organization.name, Organization.attio_id) > (name, org_id))
        stmt = stmt.order_by(Organization.name, Organization.attio_id).limit(limit + 1)
        async with self._sessionmaker() as session:
            fetched = (await session.scalars(stmt)).all()
        page = fetched[:limit]
        rows = tuple(
            OrganizationHit(
                id=org.attio_id,
                name=org.name,
                hq=org.hq_country,
                website=org.domains[0] if org.domains else None,
            )
            for org in page
        )
        next_cursor = (
            _encode_cursor(page[-1].name, page[-1].attio_id) if len(fetched) > limit else None
        )
        return OrganizationsPage(rows=rows, next_cursor=next_cursor)

    async def people(self, text: str, cursor: str | None, limit: int) -> PeoplePage:
        stmt = (
            select(PersonRow, Organization.name)
            .outerjoin(Organization, PersonRow.company_attio_id == Organization.attio_id)
            .where(PersonRow.removed_at.is_(None), *_words_match(text, PersonRow.name))
        )
        if cursor is not None:
            name, person_id = _decode_cursor(cursor)
            stmt = stmt.where(tuple_(PersonRow.name, PersonRow.attio_id) > (name, person_id))
        stmt = stmt.order_by(PersonRow.name, PersonRow.attio_id).limit(limit + 1)
        async with self._sessionmaker() as session:
            fetched = (await session.execute(stmt)).all()
        page = fetched[:limit]
        rows = tuple(
            PersonHit(
                id=person.attio_id,
                name=person.name,
                org=org_name or "",
                title=person.job_title or person.role,
                email=person.email[0] if person.email else None,
            )
            for person, org_name in page
        )
        next_cursor = None
        if len(fetched) > limit:
            last = page[-1][0]
            next_cursor = _encode_cursor(last.name, last.attio_id)
        return PeoplePage(rows=rows, next_cursor=next_cursor)
