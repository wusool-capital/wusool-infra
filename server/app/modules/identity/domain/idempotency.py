"""What an `Idempotency-Key` claim found: a new key, a repeat, or a clash."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, kw_only=True)
class Replay:
    """The resource the first request with this key created, and its status."""

    resource: str
    resource_id: str
    response_status: int


@dataclass(frozen=True, kw_only=True)
class IdempotencyClaim:
    state: Literal["claimed", "in_progress", "scope_mismatch", "replay"]
    replay: Replay | None = None
