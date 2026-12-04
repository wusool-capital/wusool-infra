"""Core profiles from `core.users`, their roles and the permissions the view grants."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import column, table, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.identity.domain.profile import CoreProfile, ProfileChanges
from app.modules.identity.domain.user import SignedInUser

# The Attio member id wins; email covers a person whose core row has no member id yet.
_MATCH = text(
    """
    SELECT id FROM core.users
    WHERE attio_workspace_member_id = :attio_id OR email = CAST(:email AS citext)
    ORDER BY (attio_workspace_member_id = :attio_id) DESC NULLS LAST
    LIMIT 1
    """
)
_PROFILE = """
    SELECT id, full_name, title, whatsapp, time_zone, slack_user_id, updated_at
    FROM core.users WHERE id = :id
"""
_ROLES = text("SELECT role_code FROM core.user_roles WHERE user_id = :id ORDER BY role_code")
_PERMISSIONS = text("SELECT permission_code FROM core.v_user_permissions WHERE user_id = :id")

_USERS = table(
    "users",
    column("id"),
    column("full_name"),
    column("title"),
    column("whatsapp"),
    column("time_zone"),
    column("updated_at"),
    schema="core",
)


async def _match(session: AsyncSession, user: SignedInUser) -> UUID | None:
    params = {"attio_id": user.id, "email": user.email.lower()}
    return (await session.execute(_MATCH, params)).scalar_one_or_none()


async def _load(session: AsyncSession, core_user_id: UUID, *, lock: bool) -> CoreProfile | None:
    sql = text(_PROFILE + (" FOR UPDATE" if lock else ""))
    row = (await session.execute(sql, {"id": core_user_id})).one_or_none()
    if row is None:
        return None
    roles = (await session.execute(_ROLES, {"id": core_user_id})).scalars().all()
    return CoreProfile(
        core_user_id=row.id,
        full_name=row.full_name,
        title=row.title,
        whatsapp=row.whatsapp,
        time_zone=row.time_zone,
        slack_user_id=row.slack_user_id,
        roles=tuple(roles),
        updated_at=row.updated_at,
    )


class PostgresProfilesReader:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self._sessionmaker = sessionmaker

    async def find(self, user: SignedInUser) -> CoreProfile | None:
        async with self._sessionmaker() as session:
            core_user_id = await _match(session, user)
            if core_user_id is None:
                return None
            return await _load(session, core_user_id, lock=False)

    async def permission_codes(self, core_user_id: UUID) -> frozenset[str]:
        async with self._sessionmaker() as session:
            codes = (await session.execute(_PERMISSIONS, {"id": core_user_id})).scalars().all()
        return frozenset(codes)


class PostgresProfileWriter:
    """Bound to the write's own session, so its reads and writes share the transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_core_user_id(self, user: SignedInUser) -> UUID | None:
        return await _match(self._session, user)

    async def lock(self, core_user_id: UUID) -> CoreProfile | None:
        return await _load(self._session, core_user_id, lock=True)

    async def update(self, core_user_id: UUID, changes: ProfileChanges) -> datetime:
        values: dict[str, str | None] = {}
        if "full_name" in changes.sent:
            values["full_name"] = changes.full_name
        if "title" in changes.sent:
            values["title"] = changes.title
        if "whatsapp" in changes.sent:
            values["whatsapp"] = changes.whatsapp
        if "time_zone" in changes.sent:
            values["time_zone"] = changes.time_zone
        stmt = (
            update(_USERS)
            .where(_USERS.c.id == core_user_id)
            .values(values)
            .returning(_USERS.c.updated_at)
        )
        return (await self._session.execute(stmt)).scalar_one()
