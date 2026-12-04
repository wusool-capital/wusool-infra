"""Ports for reading the core profile, and for changing it inside the caller's transaction."""

from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.identity.domain.profile import CoreProfile, ProfileChanges
from app.modules.identity.domain.user import SignedInUser


class ProfilesReaderPort(Protocol):
    async def find(self, user: SignedInUser) -> CoreProfile | None:
        """The core row matched by Attio member id, falling back to email."""
        ...

    async def permission_codes(self, core_user_id: UUID) -> frozenset[str]: ...


class ProfileWriterPort(Protocol):
    async def find_core_user_id(self, user: SignedInUser) -> UUID | None: ...

    async def lock(self, core_user_id: UUID) -> CoreProfile | None:
        """The profile, row-locked until the transaction ends."""
        ...

    async def update(self, core_user_id: UUID, changes: ProfileChanges) -> datetime:
        """Write the sent fields; returns the row's new `updated_at`."""
        ...
