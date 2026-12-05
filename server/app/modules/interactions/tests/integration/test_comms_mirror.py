"""The dual write into `comms`, against the real schema. Skipped where `comms` is not migrated."""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.interactions.application.ports.interaction_store import (
    NewInteraction,
    NewParticipant,
    PageBatch,
    Source,
    SyncCursor,
)
from app.modules.interactions.domain.model import Channel, Direction, Role
from app.modules.interactions.persistence import interaction_store
from app.modules.interactions.persistence.interaction_store import SqlAlchemyInteractionStore

WHEN = datetime(2026, 11, 5, 12, 0, tzinfo=UTC)
SARA = "sara@acme.com"


@pytest.fixture
async def connection(
    sessionmaker: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[uuid.UUID, str]]:
    async with sessionmaker() as session:
        if (
            await session.execute(text("SELECT to_regclass('comms.user_connections')"))
        ).scalar() is None:
            pytest.skip("the comms schema is not migrated here")
    monkeypatch.setattr(interaction_store, "core_dual_write_enabled", lambda: True)
    email = f"it-{uuid.uuid4().hex[:8]}@wusoolcapital.com"
    async with sessionmaker() as session, session.begin():
        user_id = (
            await session.execute(
                text(
                    "INSERT INTO core.users (email, full_name) VALUES (:e, 'It Test') RETURNING id"
                ),
                {"e": email},
            )
        ).scalar_one()
        connection_id = (
            await session.execute(
                text(
                    "INSERT INTO comms.user_connections (user_id, connector_code, account_label, "
                    "secret_arn, status, connected_at) "
                    "VALUES (:u, 'google', :e, 'delegated', 'connected', now()) RETURNING id"
                ),
                {"u": user_id, "e": email},
            )
        ).scalar_one()
    yield connection_id, email
    async with sessionmaker() as session, session.begin():
        # email_messages is append-only; a disposable test database may bypass its trigger.
        await session.execute(text("SET LOCAL session_replication_role = replica"))
        for sql in (
            "DELETE FROM comms.email_threads WHERE connection_id = :c",
            "DELETE FROM comms.calendar_events WHERE connection_id = :c",
            "DELETE FROM comms.user_connections WHERE id = :c",
        ):
            await session.execute(text(sql), {"c": connection_id})
        await session.execute(text("DELETE FROM core.users WHERE id = :u"), {"u": user_id})


def _mail(mailbox: str, source_id: str) -> NewInteraction:
    return NewInteraction(
        mailbox=mailbox,
        channel=Channel.EMAIL,
        source_id=source_id,
        dedupe_key=f"<{source_id}@mail>",
        occurred_at=WHEN,
        direction=Direction.INBOUND,
        thread_id=f"t-{source_id}",
        subject="Hi",
        participants=(
            NewParticipant(SARA, "acme.com", Role.FROM, "Sara"),
            NewParticipant(mailbox, "wusoolcapital.com", Role.TO),
        ),
    )


def _meeting(mailbox: str, source_id: str, guests: tuple[str, ...]) -> NewInteraction:
    return NewInteraction(
        mailbox=mailbox,
        channel=Channel.MEETING,
        source_id=source_id,
        dedupe_key=source_id,
        occurred_at=WHEN + timedelta(days=1),
        direction=None,
        thread_id=None,
        subject="Sync",
        participants=tuple(NewParticipant(g, "acme.com", Role.ATTENDEE) for g in guests),
    )


async def _count(
    maker: async_sessionmaker[AsyncSession], sql: str, connection_id: uuid.UUID
) -> int:
    async with maker() as session:
        return (await session.execute(text(sql), {"c": connection_id})).scalar_one()


async def test_mail_is_filed_under_the_connection_once_however_often_it_is_written(
    sessionmaker: async_sessionmaker[AsyncSession], connection: tuple[uuid.UUID, str]
) -> None:
    connection_id, mailbox = connection
    store = SqlAlchemyInteractionStore(sessionmaker)
    batch = PageBatch(mailbox, Source.GMAIL, (_mail(mailbox, "m1"),), (), None, connection_id)

    await store.save_page(batch)
    await store.save_page(batch)

    threads = "SELECT count(*) FROM comms.email_threads WHERE connection_id = :c"
    messages = (
        "SELECT count(*) FROM comms.email_messages m JOIN comms.email_threads t "
        "ON t.id = m.thread_id WHERE t.connection_id = :c"
    )
    people = (
        "SELECT count(*) FROM comms.email_participants p JOIN comms.email_messages m "
        "ON m.id = p.message_id JOIN comms.email_threads t ON t.id = m.thread_id "
        "WHERE t.connection_id = :c"
    )
    assert [await _count(sessionmaker, q, connection_id) for q in (threads, messages, people)] == [
        1,
        1,
        2,
    ]


async def test_a_meeting_is_updated_in_place_and_a_cancelled_one_is_flagged(
    sessionmaker: async_sessionmaker[AsyncSession], connection: tuple[uuid.UUID, str]
) -> None:
    connection_id, mailbox = connection
    store = SqlAlchemyInteractionStore(sessionmaker)
    first = _meeting(mailbox, "e1", ("a@acme.com", "b@acme.com"))
    await store.save_page(PageBatch(mailbox, Source.CALENDAR, (first,), (), None, connection_id))
    second = _meeting(mailbox, "e1", ("a@acme.com",))
    await store.save_page(PageBatch(mailbox, Source.CALENDAR, (second,), (), None, connection_id))

    attendees = (
        "SELECT count(*) FROM comms.calendar_attendees a JOIN comms.calendar_events e "
        "ON e.id = a.event_id WHERE e.connection_id = :c"
    )
    # The app role may not delete attendees, so a guest dropped from the invite stays.
    assert await _count(sessionmaker, attendees, connection_id) == 2

    await store.save_page(PageBatch(mailbox, Source.CALENDAR, (), ("e1",), None, connection_id))
    cancelled = (
        "SELECT count(*) FROM comms.calendar_events WHERE connection_id = :c AND is_cancelled"
    )
    assert await _count(sessionmaker, cancelled, connection_id) == 1


async def test_the_sync_position_is_mirrored_and_a_page_without_a_connection_writes_nothing(
    sessionmaker: async_sessionmaker[AsyncSession], connection: tuple[uuid.UUID, str]
) -> None:
    connection_id, mailbox = connection
    store = SqlAlchemyInteractionStore(sessionmaker)
    cursor = SyncCursor(mailbox, Source.GMAIL, "h100", None, WHEN, WHEN)

    await store.save_page(PageBatch(mailbox, Source.GMAIL, (), (), cursor, connection_id))
    await store.save_page(PageBatch(mailbox, Source.GMAIL, (_mail(mailbox, "m9"),), (), None))

    streams = "SELECT count(*) FROM comms.sync_cursors WHERE connection_id = :c AND cursor = 'h100'"
    threads = "SELECT count(*) FROM comms.email_threads WHERE connection_id = :c"
    assert await _count(sessionmaker, streams, connection_id) == 1
    assert await _count(sessionmaker, threads, connection_id) == 0
