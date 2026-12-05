"""The connected mailboxes, as the ingest loop reads them."""

import logging

from app.modules.connections.application.ports.connections import ConnectionStorePort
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
        return await self._vault.get(connection.secret_arn)

    async def mark_needs_attention(self, mailbox: str) -> None:
        await self._store.mark_needs_attention(mailbox.lower(), _REVOKED_ISSUE)

    async def mailboxes(self) -> tuple[str, ...]:
        return await self._store.connected_mailboxes()
