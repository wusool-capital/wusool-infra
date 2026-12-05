"""Where a person's stored Google refresh token lives."""

from typing import Protocol


class RefreshTokenStore(Protocol):
    async def refresh_token(self, mailbox: str) -> str | None:
        """The refresh token this mailbox's owner granted, or None if they haven't connected."""
        ...

    async def mark_needs_attention(self, mailbox: str) -> None:
        """Flag the connection as broken so Settings can ask the person to reconnect."""
        ...
