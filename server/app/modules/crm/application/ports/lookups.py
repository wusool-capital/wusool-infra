"""What the look-up service needs from storage."""

from typing import Protocol

from app.modules.crm.domain.lookups import OrganizationsPage, PeoplePage


class LookupsReaderPort(Protocol):
    async def organizations(self, text: str, cursor: str | None, limit: int) -> OrganizationsPage:
        """Live organizations whose name holds every word of `text`, by name."""
        ...

    async def people(self, text: str, cursor: str | None, limit: int) -> PeoplePage:
        """Live people whose name holds every word of `text`, by name."""
        ...
