"""The value objects a writer hands to `EventRecorderPort`."""

import re
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from app.modules.events.domain.details import EventDetail, NoDetail

# Mirror the CHECK constraints on `audit.events` so a bad event fails before the database.
ActorKind = Literal["user", "system", "ai", "attio"]
EventSource = Literal[
    "engine",
    "slack",
    "mcp",
    "attio",
    "gmail",
    "calendar",
    "scribe",
    "vantagekit",
    "drive",
    "system",
]
RawInputSource = Literal[
    "attio_webhook",
    "vantagekit_webhook",
    "sanity_webhook",
    "gmail_push",
    "gmail_poll",
    "calendar_push",
    "calendar_poll",
    "lead_magnet",
    "upload",
    "claude_import",
    "apollo",
    "scribe",
    "bedrock",
    "google_places",
    "firecrawl",
    "backfill",
]

_EVENT_TYPE = re.compile(r"^[a-z_]+\.[a-z_]+$")
_MAX_RAW_BYTES = 52_428_800


@dataclass(frozen=True, kw_only=True)
class EventLinks:
    """The core records an event is about; each must already exist."""

    organization_id: UUID | None = None
    person_id: UUID | None = None
    mandate_id: UUID | None = None
    counterparty_id: UUID | None = None


@dataclass(frozen=True, kw_only=True)
class EventInput:
    event_type: str
    actor_kind: ActorKind
    source: EventSource
    summary: str
    actor_user_id: UUID | None = None
    links: EventLinks = field(default_factory=EventLinks)
    source_url: str | None = None
    idempotency_key: str | None = None
    correlation_id: UUID | None = None
    raw_input_id: UUID | None = None
    detail: EventDetail = field(default_factory=NoDetail)

    def __post_init__(self) -> None:
        if not _EVENT_TYPE.fullmatch(self.event_type):
            raise ValueError(f"event_type must look like 'record.action': {self.event_type!r}")
        if not self.summary.strip():
            raise ValueError("an event needs a summary")
        if self.actor_kind == "user" and self.actor_user_id is None:
            raise ValueError("a user event needs actor_user_id")


@dataclass(frozen=True, kw_only=True)
class RawInput:
    """One input exactly as it arrived; kept forever in `audit.raw_inputs`."""

    source: RawInputSource
    content_type: str
    body: bytes
    external_id: str | None = None

    def __post_init__(self) -> None:
        if len(self.body) > _MAX_RAW_BYTES:
            raise ValueError("raw input exceeds the 50 MB cap")
