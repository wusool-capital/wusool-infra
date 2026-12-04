"""Composition root: the identity services and stores the API shares."""

from functools import lru_cache

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.identity.application.ports.idempotency import IdempotencyPort
from app.modules.identity.application.service import IdentityService
from app.modules.identity.persistence.database import get_sessionmaker
from app.modules.identity.persistence.idempotency_repository import PostgresIdempotencyRepository
from app.modules.identity.persistence.profiles_repository import PostgresProfilesReader
from app.modules.identity.persistence.users_repository import PostgresUsersRepository


@lru_cache
def identity_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return get_sessionmaker()


@lru_cache
def identity_service() -> IdentityService:
    sessionmaker = get_sessionmaker()
    return IdentityService(
        PostgresUsersRepository(sessionmaker), PostgresProfilesReader(sessionmaker)
    )


@lru_cache
def idempotency_store() -> IdempotencyPort:
    return PostgresIdempotencyRepository(get_sessionmaker())
