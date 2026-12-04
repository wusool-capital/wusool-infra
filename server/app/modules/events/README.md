# events

The event log for the new schema. Every write to a core record table records
one `audit.events` row in the same transaction: who, when, which records and
the source link. The database's `audit.capture_changes()` trigger then writes
the old and new value of each changed field to `audit.record_changes`. That
trigger refuses an update unless `wusool.event_id` names an event in the same
transaction, so no core record can change without an event.

Every input that causes a write can also be stored byte-for-byte, with its
SHA-256, in `audit.raw_inputs`, and linked from the event.

## Structure

_New to this codebase's layering? See [the modular monolith guide](../../../../docs/internal/dev/MODULAR_MONOLITH_GUIDE.md)._

```
events/
  __init__.py                       # __all__: the public contract below
  domain/event.py                   # EventInput, EventLinks, RawInput and the source vocabularies
  domain/details.py                 # typed `detail` shapes, one per event family
  application/ports/recorder.py     # EventRecorderPort Protocol
  persistence/recorder.py           # SqlAlchemyEventRecorder
```

## Using it

Build `SqlAlchemyEventRecorder(session)` on the session that makes the write,
then call `record(event)` **before** the `UPDATE`:

```python
recorder = SqlAlchemyEventRecorder(session)
await recorder.record(EventInput(event_type="organization.updated", actor_kind="attio",
                                 source="attio", summary="Organization updated from Attio",
                                 links=EventLinks(organization_id=org_id)))
await session.execute(update_statement)
```

`record` inserts the event and runs `set_config('wusool.event_id', id, true)`.
That setting lasts until the transaction ends, so every update after it is
attributed to the event. Call `record` again to attribute later updates in the
same transaction to a different event.

## Rules

- **Link only to rows that exist.** The event's links (`organization_id`,
  `person_id`, `mandate_id`, `counterparty_id`) are foreign keys. When a write
  creates a core row, record the event after the `INSERT`.
- **One update per row per event.** `audit.record_changes` is unique on
  (event, table, record, field). Updating the same field of the same row twice
  under one event fails, so record a new event between such updates.
- **Reruns are safe.** A repeated `idempotency_key` reuses the first event, and
  a repeated `(source, external_id)` reuses the first raw input. Backfill and
  resync runs key their events on the run, so a rerun leaves no duplicates.
- **Inserts need no event.** The trigger runs only on `UPDATE`. A creation is
  still recorded as an event, so the history shows it.
- **Typed detail only.** `detail` is one of the `EventDetail` dataclasses,
  serialized at the persistence boundary. Store names and ids, never values that
  could hold PII.

## Dependencies

None. `events` imports no other business module, so any module can depend on
it. The queue outbox (AZM-188) writes its message beside the event this module
records.
