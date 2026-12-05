"""Where refresh tokens are kept. Never the database."""

from typing import Protocol
from uuid import UUID


class TokenVaultPort(Protocol):
    async def put(self, core_user_id: UUID, refresh_token: str) -> str:
        """Store (or replace) this person's token and return its address."""
        ...

    async def get(self, secret_arn: str) -> str | None: ...

    async def delete(self, secret_arn: str) -> None: ...
