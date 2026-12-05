"""Who owns an address."""

from typing import Protocol
from uuid import UUID


class UserDirectoryPort(Protocol):
    async def core_user_id(self, email: str) -> UUID | None:
        """The `core.users` id of the active person with this address, or None."""
        ...
