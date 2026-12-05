"""Composition root: the identity services and stores the API shares."""

from functools import lru_cache

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.identity.application.ports.idempotency import IdempotencyPort
from app.modules.identity.application.ports.profiles import ProfileWriterPort
from app.modules.identity.application.service import IdentityService
from app.modules.identity.config import get_settings
from app.modules.identity.persistence.database import get_sessionmaker
from app.modules.identity.persistence.idempotency_repository import (
    PostgresIdempotencyRepository,
    complete_claim,
)
from app.modules.identity.persistence.profiles_repository import (
    PostgresProfilesReader,
    PostgresProfileWriter,
)
from app.modules.identity.persistence.users_repository import PostgresUsersRepository


@lru_cache
def identity_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return get_sessionmaker()


@lru_cache
def identity_service() -> IdentityService:
    sessionmaker = get_sessionmaker()
    return IdentityService(
        PostgresUsersRepository(sessionmaker, get_settings().email_domains),
        PostgresProfilesReader(sessionmaker),
    )


@lru_cache
def idempotency_store() -> IdempotencyPort:
    return PostgresIdempotencyRepository(get_sessionmaker())


def profile_writer(session: AsyncSession) -> ProfileWriterPort:
    """Bound to one write's session, so its reads and writes share that transaction."""
    return PostgresProfileWriter(session)


async def complete_idempotency_claim(session: AsyncSession, key: str, status: int) -> None:
    await complete_claim(session, key, status)
