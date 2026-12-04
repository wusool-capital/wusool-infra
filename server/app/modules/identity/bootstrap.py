"""Composition root: the one `IdentityService` the API shares."""

from functools import lru_cache

from app.modules.identity.application.service import IdentityService
from app.modules.identity.persistence.database import get_sessionmaker
from app.modules.identity.persistence.users_repository import PostgresUsersRepository


@lru_cache
def identity_service() -> IdentityService:
    return IdentityService(PostgresUsersRepository(get_sessionmaker()))
