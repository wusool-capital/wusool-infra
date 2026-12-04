"""Composition root: the one `CrmService` the API shares.

The role writer is wired from `main.py`: it lives in `ddl_commands`, which
depends on `crm`, so `crm` cannot import it without a cycle.
"""

from functools import lru_cache

from app.modules.crm.application.lookup_service import LookupService
from app.modules.crm.application.ports.roles import RoleWriterPort
from app.modules.crm.application.service import CrmService
from app.modules.crm.persistence.database import get_sessionmaker
from app.modules.crm.persistence.lookups_repository import PostgresLookupsRepository
from app.modules.crm.persistence.roles_repository import PostgresRolesRepository

_role_writer: RoleWriterPort | None = None


def configure_role_writer(writer: RoleWriterPort) -> None:
    global _role_writer
    _role_writer = writer
    crm_service.cache_clear()


@lru_cache
def crm_service() -> CrmService:
    if _role_writer is None:
        raise RuntimeError("crm role writer not configured; call configure_role_writer first")
    return CrmService(PostgresRolesRepository(get_sessionmaker()), _role_writer)


@lru_cache
def lookup_service() -> LookupService:
    return LookupService(PostgresLookupsRepository(get_sessionmaker()))
