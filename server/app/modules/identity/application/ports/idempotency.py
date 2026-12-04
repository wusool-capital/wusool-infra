"""Port for claiming an `Idempotency-Key` in its own short transaction."""

from typing import Protocol

from app.modules.identity.domain.idempotency import IdempotencyClaim


class IdempotencyPort(Protocol):
    async def claim(self, key: str, scope: str) -> IdempotencyClaim:
        """Claim `key` for `scope`, or report what the first request with it found."""
        ...

    async def release(self, key: str) -> None:
        """Free a claim whose request never completed, so the client can retry."""
        ...
