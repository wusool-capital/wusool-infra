"""One ingest pass: read each mailbox's Gmail and Calendar, store it, link addresses.

Reads only. Nothing here writes to Attio.
"""

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.modules.google_workspace import (
    CalendarEvent,
    CalendarSourcePort,
    CursorExpired,
    MailMessage,
    MailSourcePort,
    NotConnected,
)
from app.modules.interactions.application.mapping import email_to_item, event_to_item
from app.modules.interactions.application.ports.comms_links import CommsLinksPort
from app.modules.interactions.application.ports.interaction_store import (
    AddressLink,
    InteractionStorePort,
    NewInteraction,
    PageBatch,
    Source,
    SyncCursor,
)
from app.modules.interactions.application.ports.record_directory import RecordDirectoryPort
from app.modules.interactions.application.ports.review import ReviewCase, ReviewStorePort
from app.modules.interactions.domain.linking import Ambiguity, resolve_link, shared_domain_of
from app.modules.interactions.domain.windows import months_before

logger = logging.getLogger(__name__)

# Addresses of people who connected their own account, read on top of the static list.
ConnectedMailboxes = Callable[[], Awaitable[tuple[str, ...]]]

# Used only when Google issues no sync token: re-read this much recent calendar each pass.
_RECENT_CALENDAR_WINDOW = timedelta(days=7)


@dataclass(frozen=True)
class IngestConfig:
    mailboxes: tuple[str, ...]
    internal_domains: tuple[str, ...]
    backfill_months: int
    retention_months: int
    next_window_days: int


@dataclass(frozen=True)
class PassReport:
    written: int
    linked: int
    shared_emails: int
    shared_domains: int
    failures: tuple[str, ...]


def _utc_now() -> datetime:
    return datetime.now(UTC)


class IngestService:
    def __init__(
        self,
        store: InteractionStorePort,
        directory: RecordDirectoryPort,
        mail: MailSourcePort,
        calendar: CalendarSourcePort,
        config: IngestConfig,
        clock: Callable[[], datetime] = _utc_now,
        reviews: ReviewStorePort | None = None,
        connected: ConnectedMailboxes | None = None,
        comms: CommsLinksPort | None = None,
    ) -> None:
        self._comms = comms
        self._connected = connected
        self._reviews = reviews
        self._store = store
        self._directory = directory
        self._mail = mail
        self._calendar = calendar
        self._config = config
        self._clock = clock

    async def run_pass(self) -> PassReport:
        written = 0
        failures: list[str] = []
        await self._ensure_comms()
        for mailbox in await self._mailboxes():
            for source, sync in (
                (Source.GMAIL, self._sync_gmail),
                (Source.CALENDAR, self._sync_calendar),
            ):
                try:
                    written += await sync(mailbox)
                except NotConnected:
                    # Disconnected: paused, not failed. The saved position fills the gap later.
                    logger.info("interactions_mailbox_paused mailbox=%s source=%s", mailbox, source)
                except Exception:
                    # One failing mailbox must not stop the others; the next pass retries it.
                    logger.exception(
                        "interactions_sync_failed mailbox=%s source=%s", mailbox, source
                    )
                    failures.append(f"{mailbox}:{source}")
        linked = shared_emails = shared_domains = 0
        try:
            linked, shared_emails, shared_domains = await self._link_participants()
        except Exception:
            # Linking can be retried next pass; the rows it follows are already saved.
            logger.exception("interactions_link_failed")
            failures.append("linking")
        report = PassReport(written, linked, shared_emails, shared_domains, tuple(failures))
        logger.info(
            "interactions_pass written=%d linked=%d shared_emails=%d shared_domains=%d failures=%d",
            report.written,
            report.linked,
            report.shared_emails,
            report.shared_domains,
            len(report.failures),
        )
        return report

    async def _ensure_comms(self) -> None:
        if self._comms is None:
            return
        try:
            skipped = await self._comms.ensure(self._config.mailboxes)
        except Exception:
            # Filing under comms is optional; mail must keep flowing into the old tables.
            logger.exception("interactions_comms_ensure_failed")
            return
        if skipped:
            logger.warning("interactions_comms_no_user mailboxes=%s", ",".join(skipped))

    async def _connection_id(self, mailbox: str) -> UUID | None:
        if self._comms is None:
            return None
        try:
            return await self._comms.connection_id(mailbox)
        except Exception:
            logger.exception("interactions_comms_lookup_failed mailbox=%s", mailbox)
            return None

    async def _mailboxes(self) -> tuple[str, ...]:
        if self._connected is None:
            return self._config.mailboxes
        try:
            extra = await self._connected()
        except Exception:
            # The static list must keep syncing when the connections table is unreachable.
            logger.exception("interactions_connected_mailboxes_failed")
            return self._config.mailboxes
        known = {m.lower() for m in self._config.mailboxes}
        return (*self._config.mailboxes, *(m for m in extra if m.lower() not in known))

    async def purge_expired(self) -> int:
        cutoff = months_before(self._clock(), self._config.retention_months)
        return await self._store.purge_before(cutoff)

    # --- Gmail ---------------------------------------------------------------------------

    async def _sync_gmail(self, mailbox: str) -> int:
        cursor = await self._store.read_cursor(mailbox, Source.GMAIL)
        if cursor is None:
            # Bookmark first, so mail arriving mid-backfill is picked up by the first poll.
            bookmark = await self._mail.current_history_id(mailbox)
            cursor = await self._start(mailbox, Source.GMAIL, bookmark)
        now = self._clock()
        if cursor.backfill_completed_at is None:
            return await self._gmail_backfill(cursor, now)
        if cursor.cursor is None:
            return await self._gmail_recover(cursor, now)
        try:
            return await self._gmail_changes(cursor, cursor.cursor, now)
        except CursorExpired:
            logger.warning("interactions_gmail_bookmark_expired mailbox=%s", mailbox)
            return await self._gmail_recover(cursor, now)

    async def _gmail_backfill(self, cursor: SyncCursor, now: datetime) -> int:
        since = self._backfill_start(cursor, now).date()
        token = cursor.backfill_page_token
        written = 0
        while True:
            page = await self._mail.backfill_page(cursor.mailbox, since, token)
            token = page.next_page_token
            cursor = replace(cursor, backfill_page_token=token)
            if token is None:
                cursor = replace(cursor, backfill_completed_at=now, last_synced_at=now)
            items = self._email_items(cursor.mailbox, page.messages, now)
            written += await self._save(cursor.mailbox, Source.GMAIL, items, (), cursor)
            if token is None:
                return written

    async def _gmail_changes(self, cursor: SyncCursor, start_id: str, now: datetime) -> int:
        token: str | None = None
        written = 0
        while True:
            page = await self._mail.changes_page(cursor.mailbox, start_id, token)
            token = page.next_page_token
            # The bookmark moves only once every page of this poll has been saved.
            final = (
                replace(cursor, cursor=page.history_id or start_id, last_synced_at=now)
                if token is None
                else None
            )
            items = self._email_items(cursor.mailbox, page.messages, now)
            written += await self._save(cursor.mailbox, Source.GMAIL, items, (), final)
            if token is None:
                return written

    async def _gmail_recover(self, cursor: SyncCursor, now: datetime) -> int:
        """A dropped bookmark: re-read from the last sync, whatever the outage length."""
        bookmark = await self._mail.current_history_id(cursor.mailbox)
        reset = replace(
            cursor, cursor=bookmark, backfill_page_token=None, backfill_completed_at=None
        )
        await self._save(cursor.mailbox, Source.GMAIL, (), (), reset)
        return await self._gmail_backfill(reset, now)

    def _backfill_start(self, cursor: SyncCursor, now: datetime) -> datetime:
        """Stable across restarts, so a saved page token still matches its query."""
        if cursor.last_synced_at is not None:
            return cursor.last_synced_at - timedelta(days=1)
        return months_before(cursor.created_at or now, self._config.backfill_months)

    def _email_items(
        self, mailbox: str, messages: Sequence[MailMessage], now: datetime
    ) -> tuple[NewInteraction, ...]:
        earliest = months_before(now, self._config.retention_months)
        mapped = (email_to_item(mailbox, m, self._config.internal_domains) for m in messages)
        return tuple(i for i in mapped if i is not None and i.occurred_at >= earliest)

    # --- Calendar ------------------------------------------------------------------------

    async def _sync_calendar(self, mailbox: str) -> int:
        cursor = await self._store.read_cursor(mailbox, Source.CALENDAR)
        if cursor is None:
            cursor = await self._start(mailbox, Source.CALENDAR, None)
        now = self._clock()
        if cursor.backfill_completed_at is None:
            return await self._calendar_full(cursor, now)
        if cursor.cursor is None:
            return await self._calendar_read(cursor, now, now - _RECENT_CALENDAR_WINDOW, False)
        try:
            written, sync_token = await self._calendar_changes(cursor, cursor.cursor, now)
        except CursorExpired:
            logger.warning("interactions_calendar_sync_token_expired mailbox=%s", mailbox)
            return await self._calendar_full(cursor, now)
        written += await self._calendar_horizon(cursor, now)
        # Saved last, once everything above worked, so a failure re-reads the same ground.
        await self._save(
            mailbox, Source.CALENDAR, (), (), replace(cursor, cursor=sync_token, last_synced_at=now)
        )
        return written

    async def _calendar_full(self, cursor: SyncCursor, now: datetime) -> int:
        time_min = months_before(now, self._config.backfill_months)
        return await self._calendar_read(cursor, now, time_min, True)

    async def _calendar_read(
        self, cursor: SyncCursor, now: datetime, time_min: datetime, fresh_sync: bool
    ) -> int:
        """Pages through a bounded window. A full read also records the sync token."""
        time_max = now + timedelta(days=self._config.next_window_days)
        token: str | None = None
        written = 0
        while True:
            page = await self._calendar.backfill_page(cursor.mailbox, time_min, time_max, token)
            token = page.next_page_token
            final = None
            if token is None:
                final = replace(cursor, last_synced_at=now)
                if fresh_sync:
                    final = replace(final, cursor=page.next_sync_token, backfill_completed_at=now)
                    if page.next_sync_token is None:
                        logger.warning(
                            "interactions_calendar_no_sync_token mailbox=%s", cursor.mailbox
                        )
            written += await self._save_events(cursor.mailbox, page.events, now, final)
            if token is None:
                return written

    async def _calendar_changes(
        self, cursor: SyncCursor, sync_token: str, now: datetime
    ) -> tuple[int, str]:
        """Saves the changed events and returns how many, with the token for the next poll."""
        token: str | None = None
        written = 0
        while True:
            page = await self._calendar.changes_page(cursor.mailbox, sync_token, token)
            token = page.next_page_token
            written += await self._save_events(cursor.mailbox, page.events, now, None)
            if token is None:
                return written, page.next_sync_token or sync_token

    async def _calendar_horizon(self, cursor: SyncCursor, now: datetime) -> int:
        """Reads the slice of calendar that has just come inside the window.

        A changes-only sync can't see it: nobody edited those meetings. The slice runs from where
        the window ended at the last sync, minus a day, to where it ends now.
        """
        if cursor.last_synced_at is None:
            return 0
        window = timedelta(days=self._config.next_window_days)
        time_min = cursor.last_synced_at + window - timedelta(days=1)
        time_max = now + window
        token: str | None = None
        written = 0
        while True:
            page = await self._calendar.backfill_page(cursor.mailbox, time_min, time_max, token)
            token = page.next_page_token
            written += await self._save_events(cursor.mailbox, page.events, now, None)
            if token is None:
                return written

    async def _save_events(
        self,
        mailbox: str,
        events: Sequence[CalendarEvent],
        now: datetime,
        cursor: SyncCursor | None,
    ) -> int:
        # An incremental sync can't be limited by time, so keep only the window we store.
        earliest = months_before(now, self._config.retention_months)
        latest = now + timedelta(days=self._config.next_window_days)
        items: list[NewInteraction] = []
        cancelled: list[str] = []
        for event in events:
            if event.cancelled:
                cancelled.append(event.source_id)
                continue
            item = event_to_item(mailbox, event, self._config.internal_domains)
            if item is not None and earliest <= item.occurred_at <= latest:
                items.append(item)
            else:
                # We may already hold this meeting; a declined or moved-away one must stop counting.
                cancelled.append(event.source_id)
        return await self._save(mailbox, Source.CALENDAR, tuple(items), tuple(cancelled), cursor)

    # --- Shared --------------------------------------------------------------------------

    async def _start(self, mailbox: str, source: Source, cursor: str | None) -> SyncCursor:
        first = SyncCursor(mailbox, source, cursor, None, None, None)
        await self._store.save_page(
            PageBatch(mailbox, source, (), (), first, await self._connection_id(mailbox))
        )
        saved = await self._store.read_cursor(mailbox, source)
        if saved is None:
            raise RuntimeError(f"sync cursor for {mailbox} {source} was not saved")
        return saved

    async def _save(
        self,
        mailbox: str,
        source: Source,
        items: tuple[NewInteraction, ...],
        cancelled: tuple[str, ...],
        cursor: SyncCursor | None,
    ) -> int:
        batch = PageBatch(
            mailbox, source, items, cancelled, cursor, await self._connection_id(mailbox)
        )
        return await self._store.save_page(batch)

    async def _link_participants(self) -> tuple[int, int, int]:
        addresses = await self._store.unlinked_addresses(self._config.internal_domains)
        if not addresses:
            await self._sync_reviews({})  # whatever was open has been fixed
            return 0, 0, 0
        directory = await self._directory.load()
        links: list[AddressLink] = []
        cases: dict[tuple[Ambiguity, str], ReviewCase] = {}
        shared_emails = shared_domains = 0
        for address in addresses:
            resolution = resolve_link(address, directory)
            if resolution.ambiguity is Ambiguity.SHARED_EMAIL:
                shared_emails += 1
                ids = tuple(p.attio_id for p in directory.people_by_email[address])
                cases.setdefault(
                    (Ambiguity.SHARED_EMAIL, address),
                    ReviewCase(Ambiguity.SHARED_EMAIL, address, ids),
                )
            elif resolution.ambiguity is Ambiguity.SHARED_DOMAIN:
                shared_domains += 1
                shared = shared_domain_of(address, directory)
                if shared is not None:
                    cases.setdefault(
                        (Ambiguity.SHARED_DOMAIN, shared[0]),
                        ReviewCase(Ambiguity.SHARED_DOMAIN, shared[0], shared[1]),
                    )
            if resolution.person_id or resolution.organization_id:
                links.append(AddressLink(address, resolution.person_id, resolution.organization_id))
        linked = await self._store.set_links(links)
        await self._sync_reviews(cases)
        return linked, shared_emails, shared_domains

    async def _sync_reviews(self, cases: dict[tuple[Ambiguity, str], ReviewCase]) -> None:
        if self._reviews is None:
            return
        try:
            await self._reviews.sync_open(tuple(cases.values()))
        except Exception:
            # The links are already saved; the cases are found again next pass.
            logger.exception("interactions_review_save_failed")
