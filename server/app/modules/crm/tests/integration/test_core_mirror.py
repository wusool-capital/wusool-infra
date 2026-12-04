"""`SqlAlchemyCoreMirror` against the real `core` schema, inside rolled-back
transactions. Needs a reachable disposable Postgres (`DATABASE_URL`); skips otherwise.
"""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.crm import (
    CoreBuyerRole,
    CoreMandate,
    CoreNote,
    CoreOrganization,
    CorePerson,
    CoreSellerRole,
    CoreUser,
    MirrorEntity,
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


def _event(key: str | None = None) -> MirrorEvent:
    return MirrorEvent(
        actor_kind="system",
        source="engine",
        idempotency_key=key or f"test:{uuid.uuid4()}",
    )


async def _scalar(session: AsyncSession, sql: str, **params: str) -> int:
    return (await session.execute(text(sql), params)).scalar_one()


async def _seed_ref_stage(session: AsyncSession, title: str) -> None:
    """A stage, the `active` status a deal defaults to, and the stage title that maps to it."""
    await session.execute(
        text(
            "INSERT INTO ref.mandate_stages (code, label, position, phase) "
            "VALUES ('test_stage', 'Test stage', 1, 'opportunity')"
        )
    )
    await session.execute(
        text(
            "INSERT INTO ref.mandate_statuses (code, label) VALUES ('active', 'Active') "
            "ON CONFLICT (code) DO NOTHING"
        )
    )
    await session.execute(
        text(
            "INSERT INTO ref.attio_stage_map "
            "(attio_stage_title, stage_code, status_code, is_canonical) "
            "VALUES (:title, 'test_stage', NULL, true)"
        ),
        {"title": title},
    )


async def test_flag_off_writes_nothing(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CRM_CORE_DUAL_WRITE", "false")
    get_settings.cache_clear()
    attio_id = f"org-{uuid.uuid4()}"

    outcome = await core_mirror(db_session, _event()).upsert_organization(
        CoreOrganization(attio_record_id=attio_id, name="Off")
    )

    assert outcome is MirrorOutcome.UNCHANGED
    assert (
        await _scalar(
            db_session,
            "SELECT count(*) FROM core.organizations WHERE attio_record_id = :k",
            k=attio_id,
        )
        == 0
    )
    get_settings.cache_clear()


async def test_organization_writes_once_and_is_idempotent(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    attio_id = f"org-{uuid.uuid4()}"
    key = f"test:{uuid.uuid4()}"
    org = CoreOrganization(attio_record_id=attio_id, name="Acme", domains=("acme.com", "acme.co"))

    first = core_mirror(db_session, _event(key))
    assert await first.upsert_organization(org) is MirrorOutcome.WRITTEN
    assert (
        await _scalar(
            db_session,
            "SELECT count(*) FROM audit.events WHERE idempotency_key LIKE :k",
            k=f"{key}:%",
        )
        == 1
    )
    primary = (
        await db_session.execute(
            text(
                "SELECT d.domain::text FROM core.organization_domains d "
                "JOIN core.organizations o ON o.id = d.organization_id "
                "WHERE o.attio_record_id = :k AND d.is_primary"
            ),
            {"k": attio_id},
        )
    ).scalar_one()
    assert primary == "acme.com"

    replay_key = f"test:{uuid.uuid4()}"
    replay = core_mirror(db_session, _event(replay_key))
    assert await replay.upsert_organization(org) is MirrorOutcome.UNCHANGED
    assert (
        await _scalar(
            db_session,
            "SELECT count(*) FROM audit.events WHERE idempotency_key LIKE :k",
            k=f"{replay_key}:%",
        )
        == 0
    )


async def test_a_row_inserted_first_by_a_concurrent_delivery_is_updated_not_skipped(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    attio_id = f"org-{uuid.uuid4()}"
    await db_session.execute(
        text("INSERT INTO core.organizations (attio_record_id, name) VALUES (:k, 'Old')"),
        {"k": attio_id},
    )
    mirror = core_mirror(db_session, _event())
    # As if the lookup ran before the other delivery committed its insert.
    real_find = mirror._find
    calls = 0

    async def find_after_race(*args: object) -> object:
        nonlocal calls
        calls += 1
        return None if calls == 1 else await real_find(*args)  # type: ignore[arg-type]

    mirror._find = find_after_race  # type: ignore[method-assign]

    outcome = await mirror.upsert_organization(
        CoreOrganization(attio_record_id=attio_id, name="New")
    )

    assert outcome is MirrorOutcome.WRITTEN
    name = await db_session.execute(
        text("SELECT name FROM core.organizations WHERE attio_record_id = :k"), {"k": attio_id}
    )
    assert name.scalar_one() == "New"


async def test_changed_field_records_the_change(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    attio_id = f"org-{uuid.uuid4()}"
    await core_mirror(db_session, _event()).upsert_organization(
        CoreOrganization(attio_record_id=attio_id, name="Before")
    )

    outcome = await core_mirror(db_session, _event()).upsert_organization(
        CoreOrganization(attio_record_id=attio_id, name="After")
    )

    assert outcome is MirrorOutcome.WRITTEN
    change = (
        await db_session.execute(
            text(
                "SELECT rc.old_value, rc.new_value FROM audit.record_changes rc "
                "JOIN core.organizations o ON o.id::text = rc.record_id::text "
                "WHERE o.attio_record_id = :k AND rc.field_code = 'name'"
            ),
            {"k": attio_id},
        )
    ).one()
    assert (change.old_value, change.new_value) == ("Before", "After")


async def test_removal_sets_removed_at_once(db_session: AsyncSession, dual_write_on: None) -> None:
    attio_id = f"org-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())
    await mirror.upsert_organization(CoreOrganization(attio_record_id=attio_id, name="Gone"))

    assert await mirror.remove_organization(attio_id) is MirrorOutcome.WRITTEN
    assert (
        await core_mirror(db_session, _event()).remove_organization(attio_id)
        is MirrorOutcome.UNCHANGED
    )
    assert (
        await _scalar(
            db_session,
            "SELECT count(*) FROM core.organizations "
            "WHERE attio_record_id = :k AND removed_at IS NOT NULL",
            k=attio_id,
        )
        == 1
    )


async def test_ensure_organization_never_overwrites(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    attio_id = f"org-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())
    await mirror.upsert_organization(
        CoreOrganization(attio_record_id=attio_id, name="Kept", description="Detail")
    )

    assert await mirror.ensure_organization(attio_id, "Stub") is MirrorOutcome.UNCHANGED
    row = (
        await db_session.execute(
            text("SELECT name, description FROM core.organizations WHERE attio_record_id = :k"),
            {"k": attio_id},
        )
    ).one()
    assert (row.name, row.description) == ("Kept", "Detail")


async def test_buyer_role_is_skipped_without_its_organization(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    mirror = core_mirror(db_session, _event())

    outcome = await mirror.upsert_buyer_role(
        CoreBuyerRole(attio_entry_id=f"entry-{uuid.uuid4()}", organization_attio_id="missing-org")
    )

    assert outcome is MirrorOutcome.SKIPPED
    assert mirror.tally.count(MirrorEntity.BUYER_ROLE, MirrorOutcome.SKIPPED) == 0
    assert mirror.tally.skipped_total() == 1
    assert str(mirror.tally.lines()[0].reason) == "parent_missing:organization"


async def test_mandate_is_skipped_while_ref_is_empty(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    owner = f"member-{uuid.uuid4()}"
    await core_mirror(db_session, _event()).upsert_user(
        CoreUser(
            attio_workspace_member_id=owner,
            email=f"{uuid.uuid4().hex}@acme.com",
            full_name="Owner",
            is_active=True,
        )
    )
    mirror = core_mirror(db_session, _event())

    outcome = await mirror.upsert_mandate(
        CoreMandate(
            attio_record_id=f"deal-{uuid.uuid4()}",
            name="Deal",
            owner_attio_id=owner,
            stage_title="Stage",
        )
    )

    assert outcome is MirrorOutcome.SKIPPED
    assert mirror.tally.lines()[0].reason == "ref_missing:mandate_stages"


async def test_mandate_lands_once_ref_is_seeded(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    title = f"Stage {uuid.uuid4()}"
    await _seed_ref_stage(db_session, title)
    owner = f"member-{uuid.uuid4()}"
    seller = f"org-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())
    await mirror.upsert_user(
        CoreUser(
            attio_workspace_member_id=owner,
            email=f"{uuid.uuid4().hex}@acme.com",
            full_name="Owner",
            is_active=True,
        )
    )
    await mirror.upsert_organization(CoreOrganization(attio_record_id=seller, name="Seller Co"))
    await mirror.upsert_seller_role(
        CoreSellerRole(attio_entry_id=f"entry-{uuid.uuid4()}", organization_attio_id=seller)
    )
    deal = f"deal-{uuid.uuid4()}"

    outcome = await mirror.upsert_mandate(
        CoreMandate(
            attio_record_id=deal,
            name="Deal",
            owner_attio_id=owner,
            side="sell",
            client_attio_id=seller,
            stage_title=title,
        )
    )

    assert outcome is MirrorOutcome.WRITTEN
    assert (
        await _scalar(
            db_session,
            "SELECT count(*) FROM core.mandates "
            "WHERE attio_record_id = :k AND stage_code = 'test_stage'",
            k=deal,
        )
        == 1
    )


async def test_a_deal_with_no_owner_takes_its_creator_and_without_one_is_skipped(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    title = f"Stage {uuid.uuid4()}"
    await _seed_ref_stage(db_session, title)
    creator = f"member-{uuid.uuid4()}"
    seller = f"org-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())
    await mirror.upsert_user(
        CoreUser(
            attio_workspace_member_id=creator,
            email=f"{uuid.uuid4().hex}@acme.com",
            full_name="Creator",
            is_active=True,
        )
    )
    await mirror.upsert_organization(CoreOrganization(attio_record_id=seller, name="Seller Co"))
    await mirror.upsert_seller_role(
        CoreSellerRole(attio_entry_id=f"entry-{uuid.uuid4()}", organization_attio_id=seller)
    )
    owned, orphaned = f"deal-{uuid.uuid4()}", f"deal-{uuid.uuid4()}"

    def deal(key: str, creator_id: str | None) -> CoreMandate:
        return CoreMandate(
            attio_record_id=key,
            name="Deal",
            creator_attio_id=creator_id,
            side="sell",
            client_attio_id=seller,
            stage_title=title,
        )

    written = await mirror.upsert_mandate(deal(owned, creator))
    skipped = await mirror.upsert_mandate(deal(orphaned, None))

    assert (written, skipped) == (MirrorOutcome.WRITTEN, MirrorOutcome.SKIPPED)
    assert (
        await _scalar(
            db_session,
            "SELECT count(*) FROM core.mandates m JOIN core.users u ON u.id = m.owner_user_id "
            "WHERE m.attio_record_id = :k AND u.attio_workspace_member_id = :c",
            k=owned,
            c=creator,
        )
        == 1
    )


async def test_bad_value_is_skipped_and_the_session_stays_usable(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    mirror = core_mirror(db_session, _event())

    outcome = await mirror.upsert_note(
        CoreNote(
            attio_record_id=f"note-{uuid.uuid4()}",
            note_type="other",
            content="Body",
            noted_at=datetime.now(UTC),
        )
    )

    assert outcome is MirrorOutcome.SKIPPED
    assert str(mirror.tally.lines()[0].reason) == "constraint_violation"
    assert await _scalar(db_session, "SELECT 1") == 1


async def test_user_without_email_is_skipped(db_session: AsyncSession, dual_write_on: None) -> None:
    mirror = core_mirror(db_session, _event())

    outcome = await mirror.upsert_user(
        CoreUser(
            attio_workspace_member_id=f"member-{uuid.uuid4()}",
            email=None,
            full_name="No Mail",
            is_active=True,
        )
    )

    assert outcome is MirrorOutcome.SKIPPED
    assert str(mirror.tally.lines()[0].reason) == "invalid_value"


async def test_person_emails_follow_the_person_and_drop_collisions(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    shared = f"{uuid.uuid4().hex}@acme.com"
    first = f"person-{uuid.uuid4()}"
    second = f"person-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())

    await mirror.upsert_person(
        CorePerson(attio_record_id=first, full_name="First", emails=(shared,))
    )
    outcome = await mirror.upsert_person(
        CorePerson(attio_record_id=second, full_name="Second", emails=(shared,))
    )

    assert outcome is MirrorOutcome.WRITTEN
    owners = (
        (
            await db_session.execute(
                text(
                    "SELECT p.attio_record_id FROM core.person_emails e "
                    "JOIN core.people p ON p.id = e.person_id WHERE e.email::text = :email"
                ),
                {"email": shared},
            )
        )
        .scalars()
        .all()
    )
    assert owners == [first]
