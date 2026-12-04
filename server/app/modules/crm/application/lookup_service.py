"""The use cases behind the Engine's organization and person search boxes."""

from app.modules.crm.application.ports.lookups import LookupsReaderPort
from app.modules.crm.domain.lookups import OrganizationsPage, PeoplePage


class LookupService:
    def __init__(self, reader: LookupsReaderPort) -> None:
        self._reader = reader

    async def organizations(self, text: str, cursor: str | None, limit: int) -> OrganizationsPage:
        return await self._reader.organizations(text, cursor, limit)

    async def people(self, text: str, cursor: str | None, limit: int) -> PeoplePage:
        return await self._reader.people(text, cursor, limit)
