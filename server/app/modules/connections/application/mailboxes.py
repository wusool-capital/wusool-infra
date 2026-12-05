"""The connected mailboxes, as the ingest loop reads them."""

import logging
from collections.abc import Sequence
from uuid import UUID

from app.modules.connections.application.ports.connections import ConnectionStorePort
from app.modules.connections.application.ports.users import UserDirectoryPort
from app.modules.connections.application.ports.vault import TokenVaultPort
from app.modules.connections.domain.connection import ConnectionStatus

logger = logging.getLogger(__name__)

_REVOKED_ISSUE = "Google rejected the saved access. Connect again."


class ConnectedMailboxes:
    """Satisfies `google_workspace`'s `RefreshTokenStore`, and lists who to read."""

    def __init__(self, store: ConnectionStorePort, vault: TokenVaultPort) -> None:
        self._store = store
        self._vault = vault

    async def refresh_token(self, mailbox: str) -> str | None:
        connection = await self._store.live_for_mailbox(mailbox.lower())
        if connection is None or connection.status is not ConnectionStatus.CONNECTED:
            return None
        if connection.is_delegated:
            # No token of its own: the caller falls back to delegation.
            return None
        return await self._vault.get(connection.secret_arn)

    async def mark_needs_attention(self, mailbox: str) -> None:
        await self._store.mark_needs_attention(mailbox.lower(), _REVOKED_ISSUE)

    async def mailboxes(self) -> tuple[str, ...]:
        return await self._store.connected_mailboxes()

    async def connection_id(self, mailbox: str) -> UUID | None:
        connection = await self._store.live_for_mailbox(mailbox.lower())
        return connection.id if connection else None


class DelegatedConnections:
    """Gives each mailbox read by delegation a connection row, so its mail has a home."""

    def __init__(self, store: ConnectionStorePort, users: UserDirectoryPort) -> None:
        self._store = store
        self._users = users

    async def ensure(self, mailboxes: Sequence[str]) -> tuple[str, ...]:
        """Mailboxes left without a row, because no one in `core.users` has that address."""
        skipped: list[str] = []
        for mailbox in mailboxes:
            address = mailbox.lower()
            if await self._store.live_for_mailbox(address) is not None:
                continue
            user_id = await self._users.core_user_id(address)
            if user_id is None:
                skipped.append(address)
                continue
            await self._store.ensure_delegated(user_id, address)
        return tuple(skipped)
