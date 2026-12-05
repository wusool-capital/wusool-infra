"""Files a saved page under the new `comms` tables, beside the old ones.

Every item runs in its own savepoint, so a row the new schema refuses is logged and skipped
and never rolls back the old-table write. Every insert conflicts on a unique key the AZM-184
backfill also uses, so a second write cannot duplicate. Deliberately absent: the 12-month
purge (comms keeps everything) and `comms.touchpoints` (those need deal linking).
"""

import logging
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.interactions.application.ports.interaction_store import (
    NewInteraction,
    PageBatch,
    Source,
)
from app.modules.interactions.domain.model import Channel, Direction, Role

logger = logging.getLogger(__name__)

_EMAIL_ROLES = {Role.FROM: "from", Role.TO: "to", Role.CC: "cc"}


async def mirror_page(session: AsyncSession, batch: PageBatch, connection_id: UUID) -> None:
    for item in batch.items:
        try:
            async with session.begin_nested():
                if item.channel is Channel.EMAIL:
                    await _email(session, connection_id, item)
                else:
                    await _event(session, connection_id, item)
        except Exception:
            logger.exception("interactions_comms_skipped source_id=%s", item.source_id)
    try:
        async with session.begin_nested():
            if batch.cancelled_source_ids and batch.source is Source.CALENDAR:
                await _cancel_events(session, connection_id, batch.cancelled_source_ids)
            if batch.cursor is not None:
                await _cursor(session, connection_id, batch)
    except Exception:
        logger.exception("interactions_comms_cursor_skipped mailbox=%s", batch.mailbox)


async def _email(session: AsyncSession, connection_id: UUID, item: NewInteraction) -> None:
    sender = next((p for p in item.participants if p.role is Role.FROM), None)
    # The new schema needs a thread, a direction and a sender; mail without them stays old-only.
    if item.thread_id is None or item.direction is None or sender is None:
        return
    thread_id = (
        await session.execute(
            text(
                "INSERT INTO comms.email_threads (connection_id, gmail_thread_id, subject) "
                "VALUES (:c, :t, :s) ON CONFLICT (connection_id, gmail_thread_id) "
                "DO UPDATE SET subject = coalesce(comms.email_threads.subject, EXCLUDED.subject) "
                "RETURNING id"
            ),
            {"c": connection_id, "t": item.thread_id, "s": item.subject},
        )
    ).scalar_one()
    params = {
        "t": thread_id,
        "m": item.source_id,
        "d": _direction(item.direction),
        "at": item.occurred_at,
        "f": sender.email,
    }
    # The table is append-only, so a conflict must not update; read the existing id instead.
    message_id = (
        await session.execute(
            text(
                "INSERT INTO comms.email_messages "
                "(thread_id, gmail_message_id, direction, sent_at, from_email) "
                "VALUES (:t, :m, :d, :at, :f) ON CONFLICT (thread_id, gmail_message_id) "
                "DO NOTHING RETURNING id"
            ),
            params,
        )
    ).scalar_one_or_none()
    if message_id is None:
        message_id = (
            await session.execute(
                text(
                    "SELECT id FROM comms.email_messages "
                    "WHERE thread_id = :t AND gmail_message_id = :m"
                ),
                params,
            )
        ).scalar_one()
    for p in item.participants:
        role = _EMAIL_ROLES.get(p.role)
        if role is None:
            continue
        await session.execute(
            text(
                "INSERT INTO comms.email_participants (message_id, email, role, display_name) "
                "VALUES (:m, :e, :r, :n) ON CONFLICT (message_id, email, role) DO NOTHING"
            ),
            {"m": message_id, "e": p.email, "r": role, "n": p.name},
        )


async def _event(session: AsyncSession, connection_id: UUID, item: NewInteraction) -> None:
    # Google's end time isn't carried through yet, so an event ends where it starts.
    event_id = (
        await session.execute(
            text(
                "INSERT INTO comms.calendar_events "
                "(connection_id, google_event_id, starts_at, ends_at, title) "
                "VALUES (:c, :g, :at, :at, :s) ON CONFLICT (connection_id, google_event_id) "
                "DO UPDATE SET starts_at = EXCLUDED.starts_at, ends_at = EXCLUDED.ends_at, "
                "title = EXCLUDED.title, is_cancelled = false RETURNING id"
            ),
            {"c": connection_id, "g": item.source_id, "at": item.occurred_at, "s": item.subject},
        )
    ).scalar_one()
    guests = [p for p in item.participants if p.role is Role.ATTENDEE]
    for p in guests:
        await session.execute(
            text(
                "INSERT INTO comms.calendar_attendees (event_id, email, display_name) "
                "VALUES (:e, :m, :n) ON CONFLICT (event_id, email) DO UPDATE SET "
                "display_name = coalesce(EXCLUDED.display_name, "
                "comms.calendar_attendees.display_name)"
            ),
            {"e": event_id, "m": p.email, "n": p.name},
        )


async def _cancel_events(
    session: AsyncSession, connection_id: UUID, source_ids: tuple[str, ...]
) -> None:
    await session.execute(
        text(
            "UPDATE comms.calendar_events SET is_cancelled = true "
            "WHERE connection_id = :c AND google_event_id = ANY(CAST(:ids AS text[]))"
        ),
        {"c": connection_id, "ids": list(source_ids)},
    )


async def _cursor(session: AsyncSession, connection_id: UUID, batch: PageBatch) -> None:
    cursor = batch.cursor
    if cursor is None:
        return
    await session.execute(
        text(
            "INSERT INTO comms.sync_cursors (connection_id, stream, cursor, backfill_page_token, "
            "backfill_completed_at, last_synced_at) VALUES (:c, :s, :cur, :tok, :done, :last) "
            "ON CONFLICT (connection_id, stream) DO UPDATE SET cursor = EXCLUDED.cursor, "
            "backfill_page_token = EXCLUDED.backfill_page_token, "
            "backfill_completed_at = EXCLUDED.backfill_completed_at, "
            "last_synced_at = EXCLUDED.last_synced_at"
        ),
        {
            "c": connection_id,
            "s": cursor.source.value,
            "cur": cursor.cursor,
            "tok": cursor.backfill_page_token,
            "done": cursor.backfill_completed_at,
            "last": cursor.last_synced_at,
        },
    )


def _direction(direction: Direction) -> str:
    return direction.value
