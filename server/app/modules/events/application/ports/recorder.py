"""Port for writing the event log inside the caller's transaction."""

from typing import Protocol
from uuid import UUID

from app.modules.events.domain.event import EventInput, RawInput


class EventRecorderPort(Protocol):
    async def record(self, event: EventInput) -> UUID:
        """Insert one `audit.events` row and point `wusool.event_id` at it.

        A repeated `idempotency_key` reuses the first row, so reruns succeed.
        Raises on failure: a core update cannot proceed without its event.
        """
        ...

    async def record_raw_input(self, raw: RawInput) -> UUID:
        """Store `raw` byte-for-byte; a repeated `(source, external_id)` reuses the row."""
        ...
