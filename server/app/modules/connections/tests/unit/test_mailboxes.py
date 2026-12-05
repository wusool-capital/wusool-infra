from app.modules.connections.application.mailboxes import ConnectedMailboxes
from app.modules.connections.application.service import ConnectionService
from app.modules.connections.tests.unit.fakes import (
    CORE_ID,
    SCOPES,
    FakeOAuth,
    FakeStore,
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
