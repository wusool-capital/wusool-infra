"""Read/write access to the shared `meetings` table for the desktop-push
flow (dedupe check, create, completion/failure bookkeeping, stalled-summary
recovery, sync-status listing). `add()`/`flush()`/`execute()` only — never
`commit()`/`rollback()`; the caller owns the transaction boundary.

Implements `application.ports.meetings.MeetingsRepositoryPort`.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import cast, func, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Meeting
from app.modules.crm import MirrorEvent, core_mirror
from app.modules.meetings.domain.meeting_record import (
    MeetingRecord,
    MeetingStatus,
    MeetingSyncStatus,
)
from app.modules.meetings.persistence.core_mapping import to_core_meeting
from app.modules.meetings.persistence.mappers import to_meeting_record, to_meeting_status
from app.modules.utilities.domain.json_types import JsonObject


class MeetingsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_install_and_recording(
        self, install_id: str, local_recording_id: str
    ) -> MeetingRecord | None:
        stmt = select(Meeting).where(
            Meeting.install_id == install_id, Meeting.local_recording_id == local_recording_id
        )
        meeting = (await self._session.execute(stmt)).scalar_one_or_none()
        return to_meeting_record(meeting) if meeting is not None else None

    async def create(
        self,
        *,
        id: UUID,
        org_id: str | None,
        org_name_raw: str | None,
        counterparty_role: str | None,
        meeting_type: str | None,
        primary_role: str | None,
        occurred_at: datetime,
        title: str | None,
        source: str = "in_house",
        duration_s: int | None,
        transcript: str | None,
        install_id: str | None,
        local_recording_id: str | None,
        status: MeetingStatus = "summarizing",
        metadata_: JsonObject | None = None,
        user_notes: str | None = None,
    ) -> MeetingRecord:
        meeting = Meeting(
            id=id,
            org_id=org_id,
            org_name_raw=org_name_raw,
            counterparty_role=counterparty_role,
            meeting_type=meeting_type,
            primary_role=primary_role,
            occurred_at=occurred_at,
            title=title,
            source=source,
            duration_s=duration_s,
            transcript=transcript,
            install_id=install_id,
            local_recording_id=local_recording_id,
            status=status,
            # A row created `summarizing` and left with a NULL
            # `summary_started_at` could NEVER be recovered by
            # `recover_stalled` — `NULL < cutoff` is unknown, not true, in
            # SQL, so its `WHERE` clause would silently never match. Set
            # it at creation whenever the row starts in that state.
            #
            # A Python value, NOT func.now(): assigning a server-side SQL
            # expression to an ORM instance attribute leaves it "expired"
            # after flush() — reading it back (to_meeting_record does,
            # right below) triggers an implicit refresh-from-DB, which
            # raises sqlalchemy.exc.MissingGreenlet under AsyncSession
            # (confirmed live: this crashed every desktop push with a 500).
            # recover_stalled's own func.now() is fine — it's a Core
            # UPDATE...RETURNING(Meeting.id), never rereads this column
            # off an ORM instance.
            summary_started_at=datetime.now(UTC) if status == "summarizing" else None,
            metadata_=metadata_ or {},
            user_notes=user_notes,
        )
        self._session.add(meeting)
        await self._session.flush()
        record = to_meeting_record(meeting)
        await self._mirror_to_core(record.id)
        return record

    async def mark_completed(
        self,
        meeting_id: UUID,
        *,
        summary_text: str,
        summary_json: JsonObject,
        title: str | None,
    ) -> None:
        # `values` mixes str/JsonObject column values for one SQLAlchemy
        # `.values(**values)` call — an internal implementation detail,
        # not a public boundary type, so `dict[str, Any]` stays here.
        values: dict[str, Any] = {
            "status": "completed",
            "summary": summary_text,
            "summary_json": summary_json,
        }
        if title is not None:
            values["title"] = title
        await self._session.execute(
            update(Meeting)
            .where(Meeting.id == meeting_id, Meeting.removed_at.is_(None))
            .values(**values)
        )
        await self._mirror_to_core(meeting_id)

    async def mark_failed(self, meeting_id: UUID, *, reason: str) -> None:
        """Merges `failure_reason` into `metadata_` via Postgres's JSONB
        `||` concatenation operator in the UPDATE statement itself, rather
        than a `get()` + Python-side merge + separate `UPDATE` — the
        earlier read-then-write shape had a lost-update race if anything
        else touched this row's `metadata_` between the two steps.
        """
        await self._session.execute(
            update(Meeting)
            .where(Meeting.id == meeting_id, Meeting.removed_at.is_(None))
            .values(
                status="failed",
                metadata_=Meeting.metadata_.op("||")(cast({"failure_reason": reason}, JSONB)),
            )
        )
        await self._mirror_to_core(meeting_id)

    async def set_note_id(self, meeting_id: UUID, *, note_id: UUID) -> None:
        await self._session.execute(
            update(Meeting)
            .where(Meeting.id == meeting_id, Meeting.removed_at.is_(None))
            .values(note_id=note_id)
        )
        await self._mirror_to_core(meeting_id)

    async def _mirror_to_core(self, meeting_id: UUID) -> None:
        """Mirrors the meeting's current state into `comms.meetings`, in this transaction."""
        record = await self.get_by_id(meeting_id)
        core = None if record is None else to_core_meeting(record)
        if core is not None:
            await core_mirror(
                self._session, MirrorEvent(actor_kind="system", source="scribe")
            ).upsert_meeting(core)

    async def recover_stalled(self, meeting_id: UUID, *, cutoff: datetime) -> bool:
        """Conditional UPDATE that doubles as the concurrency lock: only the
        caller whose UPDATE actually matches a row (still `summarizing` and
        stalled since before `cutoff`) gets `True` back — two simultaneous
        callers for the same meeting can never both win.
        """
        stmt = (
            update(Meeting)
            .where(
                Meeting.id == meeting_id,
                Meeting.status == "summarizing",
                Meeting.summary_started_at < cutoff,
                Meeting.removed_at.is_(None),
            )
            .values(summary_started_at=func.now())
            .returning(Meeting.id)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def get_by_id(self, meeting_id: UUID) -> MeetingRecord | None:
        """Excludes a soft-deleted meeting — callers (the status poll,
        `PublishMixin`, which can only reach a row still `summarizing`, and
        `recover_stalled`'s guard above) all treat a removed meeting as gone.
        """
        # populate_existing: the identity map may hold a copy loaded before a
        # concurrent soft-delete committed, which would hide `removed_at`.
        meeting = await self._session.get(Meeting, meeting_id, populate_existing=True)
        if meeting is None or meeting.removed_at is not None:
            return None
        return to_meeting_record(meeting)

    async def soft_delete(self, meeting_id: UUID) -> bool:
        """Conditional UPDATE, matching `recover_stalled`'s shape: refuses to
        soft-delete a meeting still actively `summarizing` (the publish flow
        could otherwise write a note for a row the caller believes is gone),
        and is a no-op (returns `False`) if it's already removed.
        """
        stmt = (
            update(Meeting)
            .where(
                Meeting.id == meeting_id,
                Meeting.status != "summarizing",
                Meeting.removed_at.is_(None),
            )
            .values(removed_at=func.now())
            .returning(Meeting.id)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def update_user_notes(self, meeting_id: UUID, *, user_notes: str | None) -> bool:
        """False when the meeting is gone (missing or soft-deleted)."""
        stmt = (
            update(Meeting)
            .where(Meeting.id == meeting_id, Meeting.removed_at.is_(None))
            .values(user_notes=user_notes)
            .returning(Meeting.id)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def list_by_install_id(self, install_id: str, *, limit: int) -> list[MeetingSyncStatus]:
        """Column-scoped select — never loads full `Meeting` rows (with their
        transcript/summary columns) for what is just a sync-status listing.
        Excludes soft-deleted meetings: a deleted-from-desktop meeting must
        stop appearing in its own install's sync sweep.
        """
        stmt = (
            select(
                Meeting.id,
                Meeting.local_recording_id,
                Meeting.status,
                Meeting.summary_json.is_not(None).label("summary_available"),
            )
            .where(Meeting.install_id == install_id, Meeting.removed_at.is_(None))
            .order_by(Meeting.created_at.desc())
            .limit(limit)
        )
        rows = (await self._session.execute(stmt)).all()
        return [
            MeetingSyncStatus(
                id=row.id,
                local_recording_id=row.local_recording_id,
                status=to_meeting_status(row.status),
                summary_available=row.summary_available,
            )
            for row in rows
        ]
