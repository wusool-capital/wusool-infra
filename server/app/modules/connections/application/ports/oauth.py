"""Google's side of connecting."""

from typing import Protocol

from app.modules.connections.domain.connection import Grant


class GoogleOAuthPort(Protocol):
    async def exchange(self, code: str, redirect_uri: str, nonce: str) -> Grant:
        """Raises `GrantRefused` when the code or token is not acceptable."""
        ...

    async def revoke(self, refresh_token: str) -> None:
        """Best effort: Google forgets the grant. Never raises."""
        ...
