from app.modules.interactions.tests.fakes.ingest import FakeMail, FakeStore, make_service
from app.modules.interactions.tests.fakes.touches import JULES

HUGO = "hugo@wusoolcapital.com"


async def _connected() -> tuple[str, ...]:
    return (HUGO, JULES)


async def _broken() -> tuple[str, ...]:
    raise RuntimeError("table is missing")


def _mailboxes_read(mail: FakeMail) -> list[str]:
    return [str(who) for kind, who in mail.calls if kind == "current"]


async def test_a_connected_mailbox_is_read_after_the_listed_one_and_never_twice() -> None:
    mail = FakeMail()

    await make_service(FakeStore(), mail, connected=_connected).run_pass()

    assert _mailboxes_read(mail) == [JULES, HUGO]


async def test_listed_mailboxes_still_sync_when_the_connected_list_cannot_be_read() -> None:
    mail = FakeMail()

    report = await make_service(FakeStore(), mail, connected=_broken).run_pass()

    assert _mailboxes_read(mail) == [JULES]
    assert report.failures == ()
