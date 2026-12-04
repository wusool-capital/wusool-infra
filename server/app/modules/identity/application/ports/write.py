"""The transaction a write runs in: who is writing, and their profile and event writers."""

from typing import Protocol
from uuid import UUID

from app.modules.events import EventDetail
from app.modules.identity.application.ports.profiles import ProfileWriterPort
from app.modules.identity.domain.user import SignedInUser


class WriteUnit(Protocol):
    @property
    def user(self) -> SignedInUser: ...

    @property
    def core_user_id(self) -> UUID | None: ...

    @property
    def profiles(self) -> ProfileWriterPort: ...

    async def record(
        self, event_type: str, summary: str, detail: EventDetail | None = None
    ) -> None:
        """Record the event this write is attributed to, before the write."""
        ...
