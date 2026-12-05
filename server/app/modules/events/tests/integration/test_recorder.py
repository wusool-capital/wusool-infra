"""AZM-215 done-when: an update through the helper lands with one event and its
field changes, an update without it is refused, and a rerun succeeds."""

import uuid
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.events import (
    EventInput,
    EventLinks,
    RawInput,
    RecordsDetail,
    SqlAlchemyEventRecorder,
)


async def _seed_org(session: AsyncSession) -> UUID:
    result = await session.execute(
        text("INSERT INTO core.organizations (name) VALUES ('Acme') RETURNING id")
    )
    return result.scalar_one()


def _event(org_id: UUID, key: str | None = None) -> EventInput:
    return EventInput(
        event_type="organization.updated",
        actor_kind="system",
        source="attio",
        summary="Organization updated from Attio",
        links=EventLinks(organization_id=org_id),
        idempotency_key=key,
        detail=RecordsDetail(tables=("core.organizations",), attio_ids=("rec-1",)),
    )


async def _rename(session: AsyncSession, org_id: UUID, name: str) -> None:
    await session.execute(
        text("UPDATE core.organizations SET name = :name WHERE id = :id"),
        {"name": name, "id": org_id},
    )


async def test_update_through_the_helper_records_event_and_changes(
    db_session: AsyncSession,
) -> None:
    org_id = await _seed_org(db_session)

    event_id = await SqlAlchemyEventRecorder(db_session).record(_event(org_id))
    await _rename(db_session, org_id, "Acme Holdings")

    events = await db_session.execute(
        text("SELECT organization_id, detail->>'kind' FROM audit.events WHERE id = :id"),
        {"id": event_id},
    )
    assert events.one() == (org_id, "records")
    changes = await db_session.execute(
        text(
            "SELECT field_code, old_value, new_value FROM audit.record_changes WHERE event_id = :id"
        ),
        {"id": event_id},
    )
    assert changes.all() == [("name", "Acme", "Acme Holdings")]


async def test_update_without_an_event_is_still_refused(db_session: AsyncSession) -> None:
    org_id = await _seed_org(db_session)

    with pytest.raises(DBAPIError, match="without an event"):
        async with db_session.begin_nested():
            await _rename(db_session, org_id, "Acme Holdings")


async def test_rerun_with_the_same_key_reuses_the_event(db_session: AsyncSession) -> None:
    org_id = await _seed_org(db_session)
    recorder = SqlAlchemyEventRecorder(db_session)
    key = f"backfill:{uuid.uuid4()}"

    first = await recorder.record(_event(org_id, key))
    await _rename(db_session, org_id, "Acme Holdings")
    second = await recorder.record(_event(org_id, key))
    await _rename(db_session, org_id, "Acme Holdings")

    assert first == second
    count = await db_session.execute(
        text("SELECT count(*) FROM audit.events WHERE idempotency_key = :key"), {"key": key}
    )
    assert count.scalar_one() == 1


async def test_raw_input_is_stored_once_with_its_hash(db_session: AsyncSession) -> None:
    recorder = SqlAlchemyEventRecorder(db_session)
    raw = RawInput(
        source="attio_webhook",
        content_type="application/json",
        body=b'{"events": []}',
        external_id=f"evt-{uuid.uuid4()}",
    )

    first = await recorder.record_raw_input(raw)
    second = await recorder.record_raw_input(raw)

    assert first == second
    stored = await db_session.execute(
        text("SELECT sha256 FROM audit.raw_inputs WHERE id = :id"), {"id": first}
    )
    assert len(stored.scalar_one()) == 64


async def test_a_backfill_payload_is_a_stored_raw_input(db_session: AsyncSession) -> None:
    # The AZM-184 backfill keeps each record's payload under one source, kind in external_id.
    raw_id = await SqlAlchemyEventRecorder(db_session).record_raw_input(
        RawInput(
            source="backfill",
            content_type="application/json",
            body=b'{"values": {}}',
            external_id=f"attio:{uuid.uuid4()}",
        )
    )
    stored = await db_session.execute(
        text("SELECT source FROM audit.raw_inputs WHERE id = :id"), {"id": raw_id}
    )
    assert stored.scalar_one() == "backfill"
