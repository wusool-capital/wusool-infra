"""Which `comms` connection each mailbox belongs to."""

from collections.abc import Sequence
from typing import Protocol
from uuid import UUID


class CommsLinksPort(Protocol):
    async def ensure(self, mailboxes: Sequence[str]) -> tuple[str, ...]:
        """Makes sure each listed mailbox has a connection. Returns those that could not."""
        ...

    async def connection_id(self, mailbox: str) -> UUID | None:
        """The connection the mailbox's mail is filed under, or None when it has none."""
        ...
