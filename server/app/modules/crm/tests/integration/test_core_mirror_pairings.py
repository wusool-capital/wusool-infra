"""`/find-match` pairings (Deal_V2 deals naming a buyer and a seller) land as counterparties
on the buyer's buy-side mandate, as the go-live plan keeps them, never as mandates.

Inside rolled-back transactions. Needs a reachable disposable Postgres (`DATABASE_URL`).
"""

import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.crm import (
    CoreBuyerRole,
    CoreMandate,
    CoreOrganization,
    CorePairDeal,
    CoreSellerRole,
    CoreUser,
    MirrorEvent,
    MirrorOutcome,
    core_mirror,
)
from app.modules.crm.config import get_settings


@pytest.fixture
def dual_write_on(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("CRM_CORE_DUAL_WRITE", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _event() -> MirrorEvent:
    return MirrorEvent(actor_kind="system", source="attio", idempotency_key=f"test:{uuid.uuid4()}")


@dataclass(frozen=True)
class _Parties:
    owner: str
    buyer: str
    seller: str
    buy_mandate: str


async def _parties(session: AsyncSession, *, with_buy_mandate: bool = True) -> _Parties:
    owner, buyer, seller = (f"{k}-{uuid.uuid4()}" for k in ("member", "buyer", "seller"))
    mirror = core_mirror(session, _event())
    await mirror.upsert_user(
        CoreUser(
            attio_workspace_member_id=owner,
            email=f"{uuid.uuid4().hex}@acme.com",
            full_name="Owner",
            is_active=True,
        )
    )
    for org in (buyer, seller):
        await mirror.upsert_organization(CoreOrganization(attio_record_id=org, name=org))
    await mirror.upsert_buyer_role(
        CoreBuyerRole(attio_entry_id=f"entry-{uuid.uuid4()}", organization_attio_id=buyer)
    )
    await mirror.upsert_seller_role(
        CoreSellerRole(attio_entry_id=f"entry-{uuid.uuid4()}", organization_attio_id=seller)
    )
    buy_mandate = f"deal-{uuid.uuid4()}"
    if with_buy_mandate:
        await mirror.upsert_mandate(
            CoreMandate(
                attio_record_id=buy_mandate,
                name="Buyer mandate",
                owner_attio_id=owner,
                side="buy",
                client_attio_id=buyer,
                stage_title="Mandate signed",
            )
        )
    return _Parties(owner=owner, buyer=buyer, seller=seller, buy_mandate=buy_mandate)


def _pair(parties: _Parties, deal: str, *, status: str | None = "Active") -> CorePairDeal:
    return CorePairDeal(
        attio_record_id=deal,
        buyer_attio_id=parties.buyer,
        seller_attio_id=parties.seller,
        stage_title="Qualified",
        status_title=status,
        owner_attio_id=parties.owner,
    )


_COUNTERPARTY = text(
    "SELECT c.status_code, c.mandate_side, c.passed_reason, c.removed_at IS NOT NULL AS removed, "
    "m.attio_record_id AS mandate, o.attio_record_id AS organization, "
    "c.seller_role_id IS NOT NULL AS has_seller_role, c.buyer_role_id IS NULL AS no_buyer_role "
    "FROM core.counterparties c JOIN core.mandates m ON m.id = c.mandate_id "
    "JOIN core.organizations o ON o.id = c.organization_id "
    "WHERE c.attio_pair_deal_record_id = :k"
)
_HISTORY = text(
    "SELECT h.status_code, h.left_at IS NULL AS open FROM core.counterparty_status_history h "
    "JOIN core.counterparties c ON c.id = h.counterparty_id "
    "WHERE c.attio_pair_deal_record_id = :k ORDER BY h.entered_at, h.left_at NULLS LAST"
)


async def test_a_pairing_is_a_seller_counterparty_on_the_buyers_mandate(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    parties = await _parties(db_session)
    deal = f"deal-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())

    first = await mirror.upsert_pair_deal(_pair(parties, deal))
    again = await core_mirror(db_session, _event()).upsert_pair_deal(_pair(parties, deal))

    row = (await db_session.execute(_COUNTERPARTY, {"k": deal})).one()
    assert (first, again) == (MirrorOutcome.WRITTEN, MirrorOutcome.UNCHANGED)
    assert (row.status_code, row.mandate_side, row.mandate, row.organization) == (
        "not_contacted",
        "buy",
        parties.buy_mandate,
        parties.seller,
    )
    assert row.has_seller_role and row.no_buyer_role
    assert (await db_session.execute(_HISTORY, {"k": deal})).all() == [("not_contacted", True)]
    mandates = await db_session.execute(
        text("SELECT count(*) FROM core.mandates WHERE attio_record_id = :k"), {"k": deal}
    )
    assert mandates.scalar_one() == 0


async def test_a_passed_pairing_moves_its_status_and_history(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    parties = await _parties(db_session)
    deal = f"deal-{uuid.uuid4()}"
    await core_mirror(db_session, _event()).upsert_pair_deal(_pair(parties, deal))

    outcome = await core_mirror(db_session, _event()).upsert_pair_deal(
        _pair(parties, deal, status="Passed")
    )

    row = (await db_session.execute(_COUNTERPARTY, {"k": deal})).one()
    assert outcome is MirrorOutcome.WRITTEN
    assert (row.status_code, row.passed_reason) == ("passed", "Marked passed in Attio")
    assert (await db_session.execute(_HISTORY, {"k": deal})).all() == [
        ("not_contacted", False),
        ("passed", True),
    ]


async def test_a_pairing_mirrored_as_a_mandate_retires_that_mandate(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    # What the dual write did before this change: a sell mandate for the pairing.
    parties = await _parties(db_session)
    deal = f"deal-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())
    await mirror.upsert_mandate(
        CoreMandate(
            attio_record_id=deal,
            name="Pair",
            owner_attio_id=parties.owner,
            side="sell",
            client_attio_id=parties.seller,
            stage_title="Qualified",
        )
    )

    await core_mirror(db_session, _event()).upsert_pair_deal(_pair(parties, deal))

    removed = await db_session.execute(
        text("SELECT removed_at IS NOT NULL FROM core.mandates WHERE attio_record_id = :k"),
        {"k": deal},
    )
    assert removed.scalar_one() is True
    assert (await db_session.execute(_COUNTERPARTY, {"k": deal})).one().removed is False


async def test_removing_the_deal_removes_its_counterparty(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    parties = await _parties(db_session)
    deal = f"deal-{uuid.uuid4()}"
    await core_mirror(db_session, _event()).upsert_pair_deal(_pair(parties, deal))

    await core_mirror(db_session, _event()).remove_mandate(deal)

    assert (await db_session.execute(_COUNTERPARTY, {"k": deal})).one().removed is True


async def test_a_deal_that_loses_its_buyer_becomes_a_mandate_again(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    parties = await _parties(db_session)
    deal = f"deal-{uuid.uuid4()}"
    await core_mirror(db_session, _event()).upsert_pair_deal(_pair(parties, deal))

    outcome = await core_mirror(db_session, _event()).upsert_mandate(
        CoreMandate(
            attio_record_id=deal,
            name="Now a sell mandate",
            owner_attio_id=parties.owner,
            side="sell",
            client_attio_id=parties.seller,
            stage_title="Qualified",
        )
    )

    assert outcome is MirrorOutcome.WRITTEN
    assert (await db_session.execute(_COUNTERPARTY, {"k": deal})).one().removed is True


async def test_a_buyers_first_pairing_opens_its_buy_side_mandate_and_the_next_reuses_it(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    parties = await _parties(db_session, with_buy_mandate=False)
    first, second = f"deal-{uuid.uuid4()}", f"deal-{uuid.uuid4()}"
    other_seller = f"seller-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())
    await mirror.upsert_organization(CoreOrganization(attio_record_id=other_seller, name="S2"))
    await mirror.upsert_seller_role(
        CoreSellerRole(attio_entry_id=f"entry-{uuid.uuid4()}", organization_attio_id=other_seller)
    )

    await mirror.upsert_pair_deal(_pair(parties, first))
    again = await core_mirror(db_session, _event()).upsert_pair_deal(
        CorePairDeal(
            attio_record_id=second,
            buyer_attio_id=parties.buyer,
            seller_attio_id=other_seller,
            stage_title="Qualified",
            status_title="Active",
            owner_attio_id=parties.owner,
        )
    )

    mandate = (
        await db_session.execute(
            text(
                "SELECT id, side, status_code, name, attio_record_id FROM core.mandates "
                "WHERE code_name = :c"
            ),
            {"c": f"buy-side:{parties.buyer}"},
        )
    ).one()
    on_it = await db_session.execute(
        text("SELECT count(*) FROM core.counterparties WHERE mandate_id = :m"), {"m": mandate.id}
    )
    assert again is MirrorOutcome.WRITTEN
    assert (mandate.side, mandate.status_code, mandate.name, mandate.attio_record_id) == (
        "buy",
        "active",
        f"{parties.buyer} buy-side",
        None,
    )
    assert on_it.scalar_one() == 2


async def test_a_pairing_with_no_owner_and_no_buy_mandate_is_skipped_and_keeps_its_mandate(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    parties = await _parties(db_session, with_buy_mandate=False)
    deal = f"deal-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())
    await mirror.upsert_mandate(
        CoreMandate(
            attio_record_id=deal,
            name="Pair",
            owner_attio_id=parties.owner,
            side="sell",
            client_attio_id=parties.seller,
            stage_title="Qualified",
        )
    )
    ownerless = CorePairDeal(
        attio_record_id=deal,
        buyer_attio_id=parties.buyer,
        seller_attio_id=parties.seller,
        stage_title="Qualified",
    )

    outcome = await core_mirror(db_session, _event()).upsert_pair_deal(ownerless)

    still_live = await db_session.execute(
        text("SELECT removed_at IS NULL FROM core.mandates WHERE attio_record_id = :k"),
        {"k": deal},
    )
    assert outcome is MirrorOutcome.SKIPPED
    assert still_live.scalar_one() is True
