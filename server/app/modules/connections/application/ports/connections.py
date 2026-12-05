"""Where connection rows live."""

from typing import Protocol
from uuid import UUID

from app.modules.connections.domain.connection import Connection


class ConnectionStorePort(Protocol):
    async def live_for_user(self, core_user_id: UUID) -> Connection | None: ...

    async def live_for_mailbox(self, mailbox: str) -> Connection | None: ...

    async def connected_mailboxes(self) -> tuple[str, ...]: ...

    async def upsert(
        self, core_user_id: UUID, mailbox: str, secret_arn: str, scopes: str
    ) -> Connection:
        """One live Google connection per person: a second connect replaces the first."""
        ...

    async def revoke(self, core_user_id: UUID) -> None: ...

    async def mark_needs_attention(self, mailbox: str, issue: str) -> None: ...
