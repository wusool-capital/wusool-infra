"""Write access to the shared `notes` table for the meeting-summary pipeline.
`add()`/`flush()` only — never `commit()`/`rollback()`; the caller owns the
transaction boundary.

Implements `application.ports.notes.NotesRepositoryPort`.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func

from app.models import Note
from app.modules.crm import CoreNote, MirrorEvent, core_mirror

_BUYER_ENTRY_SQL = "SELECT legacy_entry_id FROM buyer_roles WHERE id = :id"
_SELLER_ENTRY_SQL = "SELECT legacy_entry_id FROM seller_roles WHERE id = :id"


class NotesRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        *,
        note_id: UUID | None,
        organization_id: str | None,
        note_type: str,
        content: str,
        primary_role: str | None,
        buyer_role_id: UUID | None,
        seller_role_id: UUID | None,
    ) -> UUID:
        """`note_id` is supplied when the row must reuse Attio's own record id
        (the note was already pushed to Attio); left `None` lets the column's
        own `gen_random_uuid()` server default apply (Postgres-only case, no
        Attio push).

        The insert runs inside its own savepoint: `PublishMixin.
        summarize_and_publish` has already run `mark_completed` for this
        meeting earlier in the same outer transaction by the time this runs,
        and this call's own `flush()` can fail (a bad enum-checked value, an FK
        violation). Without the savepoint, a failed flush leaves the whole
        `AsyncSession` in pending-rollback, so the outer `session.commit()`
        would raise and silently discard that already-succeeded
        `mark_completed`, stranding the meeting in `summarizing` forever. A
        savepoint rollback keeps the outer transaction usable instead.
        """
        note = Note(
            organization_id=organization_id,
            note_type=note_type,
            content=content,
            primary_role=primary_role,
            buyer_role_id=buyer_role_id,
            seller_role_id=seller_role_id,
            **({"id": note_id} if note_id is not None else {}),
        )
        async with self._session.begin_nested():
            self._session.add(note)
            await self._session.flush()
        if note_id is not None:
            await self._mirror_to_core(
                note, buyer_role_id=buyer_role_id, seller_role_id=seller_role_id
            )
        return note.id

    async def update_content(self, note_id: UUID, content: str) -> None:
        await self._session.execute(update(Note).where(Note.id == note_id).values(content=content))

    async def soft_delete(self, note_id: UUID) -> None:
        """Sets `removed_at`, mirroring the `ddl_commands` webhook's own
        `delete_note` (`persistence/attio_sync.py`), which will set the same
        column again — harmlessly — if the Attio `record.deleted` event for
        this note arrives afterward.
        """
        await self._session.execute(
            update(Note).where(Note.id == note_id).values(removed_at=func.now())
        )
        await core_mirror(
            self._session, MirrorEvent(actor_kind="system", source="scribe")
        ).remove_note(str(note_id))

    async def _mirror_to_core(
        self, note: Note, *, buyer_role_id: UUID | None, seller_role_id: UUID | None
    ) -> None:
        """Only a note that reached Attio has the key `core.notes` is keyed on."""
        mirror = core_mirror(self._session, MirrorEvent(actor_kind="system", source="scribe"))
        await mirror.upsert_note(
            CoreNote(
                attio_record_id=str(note.id),
                note_type=note.note_type.lower(),
                content=note.content,
                primary_role=note.primary_role.lower() if note.primary_role else None,
                noted_at=datetime.now(UTC),
                organization_attio_id=note.organization_id,
                buyer_role_attio_entry_id=await self._legacy_entry_id(
                    _BUYER_ENTRY_SQL, buyer_role_id
                ),
                seller_role_attio_entry_id=await self._legacy_entry_id(
                    _SELLER_ENTRY_SQL, seller_role_id
                ),
            )
        )

    async def _legacy_entry_id(self, sql: str, row_id: UUID | None) -> str | None:
        if row_id is None:
            return None
        return (await self._session.execute(text(sql), {"id": row_id})).scalar_one_or_none()
