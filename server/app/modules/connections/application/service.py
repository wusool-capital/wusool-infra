"""Connecting and disconnecting a person's Google account."""

import logging
from collections.abc import Awaitable, Callable
from uuid import UUID

from app.modules.connections.application.ports.connections import ConnectionStorePort
from app.modules.connections.application.ports.oauth import GoogleOAuthPort
from app.modules.connections.application.ports.vault import TokenVaultPort
from app.modules.connections.domain.connection import Connection, RefusalReason
from app.modules.connections.domain.errors import ConnectRefused, GrantRefused

logger = logging.getLogger(__name__)

SamePerson = Callable[[str], Awaitable[bool]]


class ConnectionService:
    def __init__(
        self,
        store: ConnectionStorePort,
        vault: TokenVaultPort,
        oauth: GoogleOAuthPort,
        required_scopes: frozenset[str],
    ) -> None:
        self._store = store
        self._vault = vault
        self._oauth = oauth
        self._required_scopes = required_scopes

    async def status(self, core_user_id: UUID) -> Connection | None:
        live = await self._store.live_for_user(core_user_id)
        # A delegated row is how Wusool reads the mailbox, not something the person connected.
        return None if live is None or live.is_delegated else live

    async def connect(
        self,
        core_user_id: UUID,
        *,
        code: str,
        redirect_uri: str,
        nonce: str,
        is_same_person: SamePerson,
    ) -> Connection:
        try:
            grant = await self._oauth.exchange(code, redirect_uri, nonce)
        except GrantRefused as exc:
            logger.warning("google_connect_refused reason=%s", exc)
            raise ConnectRefused(RefusalReason.FAILED) from exc
        # A refused grant is still live at Google, so drop it rather than leave it behind.
        if not self._required_scopes <= grant.scopes:
            await self._oauth.revoke(grant.refresh_token)
            raise ConnectRefused(RefusalReason.SCOPES_MISSING)
        if not await is_same_person(grant.email):
            await self._oauth.revoke(grant.refresh_token)
            raise ConnectRefused(RefusalReason.WRONG_ACCOUNT)
        # The vault write is by person, so a retry after a failed save just overwrites it.
        secret_arn = await self._vault.put(core_user_id, grant.refresh_token)
        return await self._store.upsert(
            core_user_id, grant.email, secret_arn, " ".join(sorted(grant.scopes))
        )

    async def disconnect(self, core_user_id: UUID) -> bool:
        live = await self._store.live_for_user(core_user_id)
        if live is None or live.is_delegated:
            return False
        # The row goes last, so a failure part-way leaves a connection the person can retry.
        token = await self._vault.get(live.secret_arn)
        if token:
            await self._oauth.revoke(token)
        await self._vault.delete(live.secret_arn)
        await self._store.revoke(core_user_id)
        return True
