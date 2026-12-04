"""The event log (`audit.events`, `audit.raw_inputs`): one event per write to
the core tables, recorded in the write's own transaction.

`audit.capture_changes()` refuses an update to a core record table unless
`wusool.event_id` names an event in the same transaction; `record` inserts the
event and sets it. A peer module, not a full-access one: consumers import this
root's `__all__`. It imports no other business module, so the module graph
stays acyclic. The queue outbox (AZM-188) builds on this recorder.
"""

from app.modules.events.application.ports.recorder import EventRecorderPort
from app.modules.events.domain.details import (
    ChangedFieldsDetail,
    EventDetail,
    NoDetail,
    RecordsDetail,
    ResourceDetail,
)
from app.modules.events.domain.event import (
    ActorKind,
    EventInput,
    EventLinks,
    EventSource,
    RawInput,
    RawInputSource,
)
from app.modules.events.persistence.recorder import SqlAlchemyEventRecorder

__all__ = [
    "ActorKind",
    "ChangedFieldsDetail",
    "EventDetail",
    "EventInput",
    "EventLinks",
    "EventRecorderPort",
    "EventSource",
    "NoDetail",
    "RawInput",
    "RawInputSource",
    "RecordsDetail",
    "ResourceDetail",
    "SqlAlchemyEventRecorder",
]
