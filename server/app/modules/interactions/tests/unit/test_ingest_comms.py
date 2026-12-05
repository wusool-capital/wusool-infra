from collections.abc import Sequence
from uuid import UUID

from app.modules.interactions.tests.fakes.ingest import (
    FakeCalendar,
    FakeMail,
    FakeStore,
    make_service,
)
from app.modules.interactions.tests.fakes.touches import JULES

CONNECTION = UUID("00000000-0000-0000-0000-0000000000aa")


class _Comms:
    def __init__(self, *, connection: UUID | None = CONNECTION, fails: bool = False) -> None:
        self.connection = connection
        self.fails = fails
        self.ensured: list[Sequence[str]] = []

    async def ensure(self, mailboxes: Sequence[str]) -> tuple[str, ...]:
        if self.fails:
            raise RuntimeError("identity is down")
        self.ensured.append(mailboxes)
        return ()

    async def connection_id(self, mailbox: str) -> UUID | None:
        if self.fails:
            raise RuntimeError("table is missing")
        return self.connection


async def test_every_saved_page_carries_the_mailboxes_connection() -> None:
    store, comms = FakeStore(), _Comms()

    await make_service(store, FakeMail(), FakeCalendar(), comms=comms).run_pass()

    assert comms.ensured == [(JULES,)]
    assert store.batches
    assert {b.connection_id for b in store.batches} == {CONNECTION}


async def test_a_mailbox_without_a_connection_is_saved_to_the_old_tables_only() -> None:
    store = FakeStore()

    await make_service(store, comms=_Comms(connection=None)).run_pass()

    assert store.batches
    assert {b.connection_id for b in store.batches} == {None}


async def test_mail_still_flows_when_the_comms_lookup_breaks() -> None:
    store = FakeStore()

    report = await make_service(store, comms=_Comms(fails=True)).run_pass()

    assert store.batches
    assert {b.connection_id for b in store.batches} == {None}
    assert report.failures == ()


async def test_a_mailbox_without_a_grant_is_paused_not_failed() -> None:
    from app.modules.google_workspace import NotConnected

    mail = FakeMail()
    mail.fail_with = NotConnected(JULES)

    report = await make_service(FakeStore(), mail).run_pass()

    assert report.failures == ()
