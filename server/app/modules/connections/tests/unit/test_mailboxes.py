from app.modules.connections.application.mailboxes import ConnectedMailboxes, DelegatedConnections
from app.modules.connections.application.service import ConnectionService
from app.modules.connections.tests.unit.fakes import (
    CORE_ID,
    SCOPES,
    FakeOAuth,
    FakeStore,
    FakeUsers,
    FakeVault,
)


async def _connected() -> tuple[ConnectedMailboxes, FakeStore]:
    store, vault = FakeStore(), FakeVault()

    async def same(_email: str) -> bool:
        return True

    await ConnectionService(store, vault, FakeOAuth(), SCOPES).connect(
        CORE_ID, code="c", redirect_uri="r", nonce="n", is_same_person=same
    )
    return ConnectedMailboxes(store, vault), store


async def test_a_connected_mailbox_yields_its_token_case_insensitively() -> None:
    mailboxes, _ = await _connected()

    assert await mailboxes.refresh_token("Jules@WusoolCapital.com") == "refresh-1"
    assert await mailboxes.mailboxes() == ("jules@wusoolcapital.com",)


async def test_an_unknown_mailbox_has_no_token() -> None:
    mailboxes, _ = await _connected()

    assert await mailboxes.refresh_token("nobody@wusoolcapital.com") is None


async def test_a_mailbox_that_needs_attention_drops_out() -> None:
    mailboxes, _ = await _connected()

    await mailboxes.mark_needs_attention("jules@wusoolcapital.com")

    assert await mailboxes.refresh_token("jules@wusoolcapital.com") is None
    assert await mailboxes.mailboxes() == ()


async def test_a_delegated_mailbox_gets_a_row_but_no_token_and_is_not_listed_as_connected() -> None:
    store = FakeStore()
    users = FakeUsers({"jules@wusoolcapital.com": CORE_ID})

    skipped = await DelegatedConnections(store, users).ensure(["Jules@wusoolcapital.com"])

    mailboxes = ConnectedMailboxes(store, FakeVault())
    assert skipped == ()
    assert await mailboxes.connection_id("jules@wusoolcapital.com") is not None
    assert await mailboxes.refresh_token("jules@wusoolcapital.com") is None
    assert await mailboxes.mailboxes() == ()


async def test_a_mailbox_nobody_owns_is_skipped_and_reported() -> None:
    skipped = await DelegatedConnections(FakeStore(), FakeUsers()).ensure(
        ["tech@wusoolcapital.com"]
    )

    assert skipped == ("tech@wusoolcapital.com",)


async def test_connecting_takes_over_the_delegated_row_and_keeps_its_id() -> None:
    store = FakeStore()
    await DelegatedConnections(store, FakeUsers({"jules@wusoolcapital.com": CORE_ID})).ensure(
        ["jules@wusoolcapital.com"]
    )
    row = await store.live_for_user(CORE_ID)
    assert row is not None
    service = ConnectionService(store, FakeVault(), FakeOAuth(), SCOPES)

    assert await service.status(CORE_ID) is None
    assert await service.disconnect(CORE_ID) is False
    after = await store.live_for_user(CORE_ID)
    assert after is not None
    assert after.id == row.id
