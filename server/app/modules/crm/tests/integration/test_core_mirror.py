"""`SqlAlchemyCoreMirror` against the real `core` schema, inside rolled-back
transactions. Needs a reachable disposable Postgres (`DATABASE_URL`); skips otherwise.
"""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import RowMapping, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.crm import (
    CoreBuyerRole,
    CoreInteractionStats,
    CoreMandate,
    CoreMandateStats,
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
from app.modules.crm.domain.core_records import CONSTRAINT_VIOLATION, OPTION_MAP_MISSING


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
    """A unique stage title that maps to the seeded `lead` stage (status defaults to active)."""
    await session.execute(
        text(
            "INSERT INTO ref.attio_stage_map "
            "(attio_stage_title, stage_code, status_code, is_canonical) "
            "VALUES (:title, 'lead', NULL, false)"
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


async def test_mandate_is_skipped_when_its_stage_is_unmapped(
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
            "SELECT count(*) FROM core.mandates WHERE attio_record_id = :k AND stage_code = 'lead'",
            k=deal,
        )
        == 1
    )


async def _mandate_on_status_title(
    session: AsyncSession, title: str, history: tuple[str, ...]
) -> tuple[str, str]:
    """Mirror a deal whose Attio stage is `title` after `history`; return its stage and status."""
    owner, seller, deal = (f"{kind}-{uuid.uuid4()}" for kind in ("member", "org", "deal"))
    await session.execute(
        text("INSERT INTO deals (attio_id, name) VALUES (:k, 'Deal')"), {"k": deal}
    )
    for hours_ago, stage in enumerate(reversed(history), start=1):
        await session.execute(
            text(
                "INSERT INTO deal_stage_events (deal_attio_id, to_stage, ts) "
                "VALUES (:k, :stage, now() - make_interval(hours => :h))"
            ),
            {"k": deal, "stage": stage, "h": hours_ago},
        )
    mirror = core_mirror(session, _event())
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
    row = (
        await session.execute(
            text("SELECT stage_code, status_code FROM core.mandates WHERE attio_record_id = :k"),
            {"k": deal},
        )
    ).one()
    return row.stage_code, row.status_code


@pytest.mark.parametrize(
    ("title", "status"), [("On Hold", "on_hold"), ("Passed", "passed"), ("Failed", "lost")]
)
async def test_a_status_title_keeps_the_last_real_stage_and_sets_the_status(
    db_session: AsyncSession, dual_write_on: None, title: str, status: str
) -> None:
    history = ("Qualified", "Outreach", title)
    assert await _mandate_on_status_title(db_session, title, history) == ("outreach", status)


async def test_a_status_title_with_no_stage_history_falls_back_to_lead(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    assert await _mandate_on_status_title(db_session, "Passed", ()) == ("lead", "passed")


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


async def _list_changes(session: AsyncSession, table: str, field: str) -> list[tuple[str, str]]:
    rows = await session.execute(
        text(
            "SELECT coalesce(old_value, ''), new_value FROM audit.record_changes "
            "WHERE table_name = :t AND field_code = :f ORDER BY id"
        ),
        {"t": table, "f": field},
    )
    return [(str(r[0]), str(r[1])) for r in rows]


async def test_a_changed_email_list_is_recorded_on_the_person(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    person = f"person-{uuid.uuid4()}"
    a, b, c = (f"{tag}-{uuid.uuid4().hex}@acme.com" for tag in ("a", "b", "c"))
    await core_mirror(db_session, _event()).upsert_person(
        CorePerson(attio_record_id=person, full_name="P", emails=(a, b))
    )
    await core_mirror(db_session, _event()).upsert_person(
        CorePerson(attio_record_id=person, full_name="P", emails=(a, c))
    )
    await core_mirror(db_session, _event()).upsert_person(
        CorePerson(attio_record_id=person, full_name="P", emails=(a, c))
    )

    changes = await _list_changes(db_session, "core.people", "emails")
    assert changes[-2:] == [("", f"{a},{b}"), (f"{a},{b}", f"{a},{c}")]


async def test_a_changed_domain_list_is_recorded_on_the_organization(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    org = f"org-{uuid.uuid4()}"
    first, second = (f"{tag}{uuid.uuid4().hex[:10]}.com" for tag in ("first", "second"))
    await core_mirror(db_session, _event()).upsert_organization(
        CoreOrganization(attio_record_id=org, name="Org", domains=(first,))
    )
    await core_mirror(db_session, _event()).upsert_organization(
        CoreOrganization(attio_record_id=org, name="Org", domains=(second, first))
    )

    changes = await _list_changes(db_session, "core.organizations", "domains")
    assert changes[-2:] == [("", first), (first, f"{second},{first}")]


async def test_a_user_change_keeps_its_field_history(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    member = f"member-{uuid.uuid4()}"
    email = f"{uuid.uuid4().hex}@acme.com"
    user = CoreUser(attio_workspace_member_id=member, email=email, full_name="Old", is_active=True)
    await core_mirror(db_session, _event()).upsert_user(user)
    await core_mirror(db_session, _event()).upsert_user(
        CoreUser(attio_workspace_member_id=member, email=email, full_name="New", is_active=True)
    )

    rows = await db_session.execute(
        text(
            "SELECT c.old_value, c.new_value FROM audit.record_changes c "
            "JOIN core.users u ON u.id = c.record_id "
            "WHERE c.table_name = 'core.users' AND c.field_code = 'full_name' "
            "AND u.attio_workspace_member_id = :m"
        ),
        {"m": member},
    )
    assert [tuple(r) for r in rows] == [("Old", "New")]


async def test_a_connection_score_lands_once_and_records_its_change(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    org = f"org-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())
    await mirror.upsert_organization(CoreOrganization(attio_record_id=org, name="Scored"))

    first = await core_mirror(db_session, _event()).set_organization_score(org, Decimal("42.50"))
    again = await core_mirror(db_session, _event()).set_organization_score(org, Decimal("42.50"))
    moved = await core_mirror(db_session, _event()).set_organization_score(org, Decimal("47.00"))

    assert (first, again, moved) == (
        MirrorOutcome.WRITTEN,
        MirrorOutcome.UNCHANGED,
        MirrorOutcome.WRITTEN,
    )
    score = await db_session.execute(
        text(
            "SELECT s.connection_strength_score FROM core.organization_interaction_stats s "
            "JOIN core.organizations o ON o.id = s.organization_id WHERE o.attio_record_id = :k"
        ),
        {"k": org},
    )
    assert score.scalar_one() == Decimal("47.00")
    assert await _list_changes(
        db_session, "core.organization_interaction_stats", "connection_strength_score"
    ) == [("42.50", "47.00")]


async def test_a_score_for_a_person_not_in_core_is_skipped(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    mirror = core_mirror(db_session, _event())

    outcome = await mirror.set_person_score(f"person-{uuid.uuid4()}", Decimal("10"))

    assert outcome is MirrorOutcome.SKIPPED


async def test_buyer_role_deal_counts_land(db_session: AsyncSession, dual_write_on: None) -> None:
    org, entry = f"org-{uuid.uuid4()}", f"entry-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())
    await mirror.upsert_organization(CoreOrganization(attio_record_id=org, name="Buyer Co"))
    await mirror.upsert_buyer_role(
        CoreBuyerRole(
            attio_entry_id=entry, organization_attio_id=org, deals_introduced=3, deals_converted=1
        )
    )

    counts = await db_session.execute(
        text(
            "SELECT deals_introduced, deals_converted FROM core.buyer_roles "
            "WHERE attio_entry_id = :k"
        ),
        {"k": entry},
    )
    assert tuple(counts.one()) == (3, 1)


async def _seed_link_refs(session: AsyncSession, prefix: str) -> None:
    """Two sectors, a global geography, and the Attio titles that map to them."""
    await session.execute(
        text(
            "INSERT INTO ref.sectors (code, label) VALUES "
            "(:fintech, :fintech_label), (:health, :health_label)"
        ),
        {
            "fintech": f"{prefix}_fintech",
            "fintech_label": f"{prefix} fintech",
            "health": f"{prefix}_health",
            "health_label": f"{prefix} health",
        },
    )
    await session.execute(
        text("INSERT INTO ref.geographies (code, label, kind) VALUES (:code, :label, 'global')"),
        {"code": f"{prefix}_global", "label": f"{prefix} global"},
    )
    await session.execute(
        text(
            "INSERT INTO ref.attio_option_map "
            "(attio_parent, attio_attribute, attio_option_title, ref_table, ref_code) "
            "VALUES ('organizations', 'sector_focus', :fintech_title, 'ref.sectors', :fintech), "
            "('organizations', 'sector_focus', :health_title, 'ref.sectors', :health), "
            "('organizations', 'geographic_focus', :geo_title, 'ref.geographies', :geo), "
            "('buyer_role', 'target_region', :geo_title, 'ref.geographies', :geo), "
            "('buyer_role', 'target_vertical', :fintech_title, 'ref.sectors', :fintech), "
            "('seller_role', 'sector', :health_title, 'ref.sectors', :health)"
        ),
        {
            "fintech_title": f"{prefix} Fintech title",
            "health_title": f"{prefix} Health title",
            "geo_title": f"{prefix} Global title",
            "fintech": f"{prefix}_fintech",
            "health": f"{prefix}_health",
            "geo": f"{prefix}_global",
        },
    )


async def test_links_are_counted_for_unmapped_titles_and_the_parent_still_writes(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    attio_id = f"org-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())

    outcome = await mirror.upsert_organization(
        CoreOrganization(
            attio_record_id=attio_id,
            name="Unseeded",
            types=("VC",),
            sector_focus=("Unmapped sector",),
        )
    )

    assert outcome is MirrorOutcome.WRITTEN
    assert (
        mirror.tally.count(MirrorEntity.ORGANIZATION, MirrorOutcome.SKIPPED, OPTION_MAP_MISSING)
        == 2
    )
    assert (
        await _scalar(
            db_session,
            "SELECT count(*) FROM core.organization_sector_focus j "
            "JOIN core.organizations o ON o.id = j.organization_id WHERE o.attio_record_id = :k",
            k=attio_id,
        )
        == 0
    )


async def test_seeded_links_land_and_an_unchanged_set_writes_nothing(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    prefix = f"lk{uuid.uuid4().hex[:8]}"
    await _seed_link_refs(db_session, prefix)
    attio_id = f"org-{uuid.uuid4()}"
    org = CoreOrganization(
        attio_record_id=attio_id,
        name="Linked",
        sector_focus=(f"{prefix} Fintech title",),
        geographic_focus=(f"{prefix} Global title",),
    )
    assert await core_mirror(db_session, _event()).upsert_organization(org) is MirrorOutcome.WRITTEN

    sectors = await db_session.execute(
        text(
            "SELECT j.sector_code FROM core.organization_sector_focus j "
            "JOIN core.organizations o ON o.id = j.organization_id WHERE o.attio_record_id = :k"
        ),
        {"k": attio_id},
    )
    assert sectors.scalars().all() == [f"{prefix}_fintech"]

    rerun_key = f"test:{uuid.uuid4()}"
    second = core_mirror(db_session, _event(rerun_key))
    assert await second.upsert_organization(org) is MirrorOutcome.UNCHANGED
    assert (
        await _scalar(
            db_session,
            "SELECT count(*) FROM audit.events WHERE idempotency_key LIKE :k",
            k=f"{rerun_key}:%",
        )
        == 0
    )


async def test_a_changed_link_set_replaces_links_and_records_the_parent(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    prefix = f"lk{uuid.uuid4().hex[:8]}"
    await _seed_link_refs(db_session, prefix)
    attio_id = f"org-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())
    await mirror.upsert_organization(
        CoreOrganization(
            attio_record_id=attio_id, name="Moves", sector_focus=(f"{prefix} Fintech title",)
        )
    )

    changed_key = f"test:{uuid.uuid4()}"
    outcome = await core_mirror(db_session, _event(changed_key)).upsert_organization(
        CoreOrganization(
            attio_record_id=attio_id, name="Moves", sector_focus=(f"{prefix} Health title",)
        )
    )

    assert outcome is MirrorOutcome.WRITTEN
    codes = await db_session.execute(
        text(
            "SELECT j.sector_code FROM core.organization_sector_focus j "
            "JOIN core.organizations o ON o.id = j.organization_id WHERE o.attio_record_id = :k"
        ),
        {"k": attio_id},
    )
    assert codes.scalars().all() == [f"{prefix}_health"]
    changes = await db_session.execute(
        text(
            "SELECT rc.old_value, rc.new_value FROM audit.record_changes rc "
            "JOIN core.organizations o ON o.id = rc.record_id "
            "JOIN audit.events e ON e.id = rc.event_id "
            "WHERE o.attio_record_id = :k AND rc.field_code = 'sector_focus' "
            "AND e.idempotency_key LIKE :key ORDER BY rc.created_at"
        ),
        {"k": attio_id, "key": f"{changed_key}:%"},
    )
    assert [tuple(row) for row in changes.all()] == [(f"{prefix}_fintech", f"{prefix}_health")]


async def test_buyer_role_geographies_and_sector_resolve_and_count_unknown_titles(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    prefix = f"lk{uuid.uuid4().hex[:8]}"
    await _seed_link_refs(db_session, prefix)
    org_id = f"org-{uuid.uuid4()}"
    entry = f"entry-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())
    await mirror.upsert_organization(CoreOrganization(attio_record_id=org_id, name="Buyer Co"))

    outcome = await mirror.upsert_buyer_role(
        CoreBuyerRole(
            attio_entry_id=entry,
            organization_attio_id=org_id,
            target_regions=(f"{prefix} Global title", "Unknown region"),
            target_vertical=f"{prefix} Fintech title",
        )
    )

    assert outcome is MirrorOutcome.WRITTEN
    assert (
        mirror.tally.count(MirrorEntity.BUYER_ROLE, MirrorOutcome.SKIPPED, OPTION_MAP_MISSING) == 1
    )
    geographies = await db_session.execute(
        text(
            "SELECT g.geography_code FROM core.buyer_role_geographies g "
            "JOIN core.buyer_roles b ON b.id = g.buyer_role_id WHERE b.attio_entry_id = :k"
        ),
        {"k": entry},
    )
    assert geographies.scalars().all() == [f"{prefix}_global"]
    sector = await _scalar(
        db_session,
        "SELECT count(*) FROM core.buyer_roles WHERE attio_entry_id = :k "
        f"AND target_sector_code = '{prefix}_fintech'",
        k=entry,
    )
    assert sector == 1


async def test_seller_role_sectors_land_from_the_sector_titles(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    prefix = f"lk{uuid.uuid4().hex[:8]}"
    await _seed_link_refs(db_session, prefix)
    org_id = f"org-{uuid.uuid4()}"
    entry = f"entry-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())
    await mirror.upsert_organization(CoreOrganization(attio_record_id=org_id, name="Seller Co"))

    outcome = await mirror.upsert_seller_role(
        CoreSellerRole(
            attio_entry_id=entry,
            organization_attio_id=org_id,
            sectors=(f"{prefix} Health title",),
        )
    )

    assert outcome is MirrorOutcome.WRITTEN
    sectors = await db_session.execute(
        text(
            "SELECT s.sector_code FROM core.seller_role_sectors s "
            "JOIN core.seller_roles r ON r.id = s.seller_role_id WHERE r.attio_entry_id = :k"
        ),
        {"k": entry},
    )
    assert sectors.scalars().all() == [f"{prefix}_health"]


async def test_a_value_the_column_rounds_is_unchanged_on_the_next_write(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    org_id = f"org-{uuid.uuid4()}"
    entry = f"entry-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())
    await mirror.upsert_organization(CoreOrganization(attio_record_id=org_id, name="Seller Co"))
    role = CoreSellerRole(
        attio_entry_id=entry,
        organization_attio_id=org_id,
        lead_quality_score=Decimal("33.333"),
    )
    await mirror.upsert_seller_role(role)

    again = await core_mirror(db_session, _event()).upsert_seller_role(role)

    assert again is MirrorOutcome.UNCHANGED


async def test_second_buyer_role_without_a_sector_hits_the_org_sector_index(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    org_id = f"org-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())
    await mirror.upsert_organization(CoreOrganization(attio_record_id=org_id, name="Two Roles"))

    first = await mirror.upsert_buyer_role(
        CoreBuyerRole(attio_entry_id=f"entry-{uuid.uuid4()}", organization_attio_id=org_id)
    )
    second = await mirror.upsert_buyer_role(
        CoreBuyerRole(attio_entry_id=f"entry-{uuid.uuid4()}", organization_attio_id=org_id)
    )

    assert first is MirrorOutcome.WRITTEN
    assert second is MirrorOutcome.SKIPPED
    assert (
        mirror.tally.count(MirrorEntity.BUYER_ROLE, MirrorOutcome.SKIPPED, CONSTRAINT_VIOLATION)
        == 1
    )


_TOUCHED = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)
_LATER = datetime(2026, 12, 2, 9, 30, tzinfo=UTC)


async def _seed_member(session: AsyncSession, member: str) -> UUID:
    await core_mirror(session, _event()).upsert_user(
        CoreUser(
            attio_workspace_member_id=member,
            email=f"{uuid.uuid4().hex}@acme.com",
            full_name="Member",
            is_active=True,
        )
    )
    return await _user_uuid(session, member)


async def _user_uuid(session: AsyncSession, member: str) -> UUID:
    return (
        await session.execute(
            text("SELECT id FROM core.users WHERE attio_workspace_member_id = :k"), {"k": member}
        )
    ).scalar_one()


async def _org_stats(session: AsyncSession, attio_id: str) -> RowMapping | None:
    return (
        (
            await session.execute(
                text(
                    "SELECT s.* FROM core.organization_interaction_stats s "
                    "JOIN core.organizations o ON o.id = s.organization_id "
                    "WHERE o.attio_record_id = :k"
                ),
                {"k": attio_id},
            )
        )
        .mappings()
        .one_or_none()
    )


async def test_organization_stats_land_with_the_organization(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    owner = f"member-{uuid.uuid4()}"
    owner_id = await _seed_member(db_session, owner)
    attio_id = f"org-{uuid.uuid4()}"
    stats = CoreInteractionStats(
        last_interaction_at=_TOUCHED,
        last_channel="email",
        last_subject="Intro",
        last_owner_attio_id=owner,
    )

    outcome = await core_mirror(db_session, _event()).upsert_organization(
        CoreOrganization(attio_record_id=attio_id, name="Stats Co", interaction_stats=stats)
    )

    assert outcome is MirrorOutcome.WRITTEN
    row = await _org_stats(db_session, attio_id)
    assert row is not None
    assert (row["last_interaction_at"], row["last_channel"], row["last_subject"]) == (
        _TOUCHED,
        "email",
        "Intro",
    )
    assert row["last_owner_user_id"] == owner_id
    assert row["computed_at"] is not None


async def test_unchanged_organization_stats_write_nothing(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    attio_id = f"org-{uuid.uuid4()}"
    org = CoreOrganization(
        attio_record_id=attio_id,
        name="Steady",
        interaction_stats=CoreInteractionStats(last_interaction_at=_TOUCHED, last_subject="Same"),
    )
    await core_mirror(db_session, _event()).upsert_organization(org)
    before = await _org_stats(db_session, attio_id)

    replay_key = f"test:{uuid.uuid4()}"
    outcome = await core_mirror(db_session, _event(replay_key)).upsert_organization(org)

    assert outcome is MirrorOutcome.UNCHANGED
    assert await _org_stats(db_session, attio_id) == before
    assert (
        await _scalar(
            db_session,
            "SELECT count(*) FROM audit.events WHERE idempotency_key LIKE :k",
            k=f"{replay_key}:%",
        )
        == 0
    )


async def test_changed_stat_updates_the_row_and_records_the_parent_event(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    attio_id = f"org-{uuid.uuid4()}"
    await core_mirror(db_session, _event()).upsert_organization(
        CoreOrganization(
            attio_record_id=attio_id,
            name="Moves",
            interaction_stats=CoreInteractionStats(last_subject="Intro"),
        )
    )

    changed_key = f"test:{uuid.uuid4()}"
    outcome = await core_mirror(db_session, _event(changed_key)).upsert_organization(
        CoreOrganization(
            attio_record_id=attio_id,
            name="Moves",
            interaction_stats=CoreInteractionStats(last_subject="Follow-up"),
        )
    )

    assert outcome is MirrorOutcome.WRITTEN
    row = await _org_stats(db_session, attio_id)
    assert row is not None and row["last_subject"] == "Follow-up"
    event = (
        await db_session.execute(
            text("SELECT event_type FROM audit.events WHERE idempotency_key LIKE :k"),
            {"k": f"{changed_key}:%"},
        )
    ).one()
    assert event.event_type == "organization.synced"
    changes = await db_session.execute(
        text(
            "SELECT rc.field_code, rc.old_value, rc.new_value FROM audit.record_changes rc "
            "JOIN audit.events e ON e.id = rc.event_id "
            "JOIN core.organizations o ON o.id = rc.record_id "
            "WHERE o.attio_record_id = :k "
            "AND rc.table_name = 'core.organization_interaction_stats' "
            "AND e.idempotency_key LIKE :key"
        ),
        {"k": attio_id, "key": f"{changed_key}:%"},
    )
    assert [tuple(row) for row in changes.all()] == [("last_subject", "Intro", "Follow-up")]


async def test_unknown_owner_leaves_the_actor_null_and_the_row_writes(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    attio_id = f"org-{uuid.uuid4()}"
    stranger = f"member-{uuid.uuid4()}"

    outcome = await core_mirror(db_session, _event()).upsert_organization(
        CoreOrganization(
            attio_record_id=attio_id,
            name="Orphan Owner",
            interaction_stats=CoreInteractionStats(
                last_interaction_at=_TOUCHED, last_owner_attio_id=stranger
            ),
        )
    )

    assert outcome is MirrorOutcome.WRITTEN
    row = await _org_stats(db_session, attio_id)
    assert row is not None
    assert (row["last_owner_user_id"], row["last_interaction_at"]) == (None, _TOUCHED)


async def test_person_stats_land_with_the_person(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    strongest = f"member-{uuid.uuid4()}"
    strongest_id = await _seed_member(db_session, strongest)
    attio_id = f"person-{uuid.uuid4()}"

    outcome = await core_mirror(db_session, _event()).upsert_person(
        CorePerson(
            attio_record_id=attio_id,
            full_name="Jane",
            interaction_stats=CoreInteractionStats(
                last_channel="meeting", strongest_connection_attio_id=strongest
            ),
        )
    )

    assert outcome is MirrorOutcome.WRITTEN
    row = (
        (
            await db_session.execute(
                text(
                    "SELECT s.last_channel, s.strongest_connection_user_id "
                    "FROM core.person_interaction_stats s JOIN core.people p ON p.id = s.person_id "
                    "WHERE p.attio_record_id = :k"
                ),
                {"k": attio_id},
            )
        )
        .mappings()
        .one()
    )
    assert (row["last_channel"], row["strongest_connection_user_id"]) == ("meeting", strongest_id)


async def test_mandate_stats_land_with_a_written_mandate(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    title = f"Stage {uuid.uuid4()}"
    await _seed_ref_stage(db_session, title)
    owner = f"member-{uuid.uuid4()}"
    owner_id = await _seed_member(db_session, owner)
    seller = f"org-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())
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
            interaction_stats=CoreMandateStats(
                last_interaction_at=_TOUCHED,
                last_subject="Kickoff",
                last_owner_attio_id=owner,
                connection_strength="Strong",
            ),
        )
    )

    assert outcome is MirrorOutcome.WRITTEN
    row = (
        (
            await db_session.execute(
                text(
                    "SELECT s.* FROM core.mandate_interaction_stats s "
                    "JOIN core.mandates m ON m.id = s.mandate_id WHERE m.attio_record_id = :k"
                ),
                {"k": deal},
            )
        )
        .mappings()
        .one()
    )
    assert (row["last_subject"], row["connection_strength"], row["last_owner_user_id"]) == (
        "Kickoff",
        "Strong",
        owner_id,
    )


async def _seed_person_roles(session: AsyncSession, prefix: str) -> None:
    """Three person roles and the Attio titles that map to them, under `person` / `role`."""
    for code in ("founder", "lp", "advisor"):
        await session.execute(
            text("INSERT INTO ref.person_roles (code, label) VALUES (:code, :label)"),
            {"code": f"{prefix}_{code}", "label": f"{prefix} {code}"},
        )
        await session.execute(
            text(
                "INSERT INTO ref.attio_option_map "
                "(attio_parent, attio_attribute, attio_option_title, ref_table, ref_code) "
                "VALUES ('person', 'role', :title, 'ref.person_roles', :code)"
            ),
            {"title": f"{prefix} {code} title", "code": f"{prefix}_{code}"},
        )


async def _role_codes(session: AsyncSession, person: str) -> list[str]:
    rows = await session.execute(
        text(
            "SELECT j.role_code FROM core.person_roles j "
            "JOIN core.people p ON p.id = j.person_id WHERE p.attio_record_id = :k "
            "ORDER BY j.role_code"
        ),
        {"k": person},
    )
    return list(rows.scalars().all())


async def test_legacy_ids_and_avatar_land_on_their_rows(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    org, person, note = f"org-{uuid.uuid4()}", f"person-{uuid.uuid4()}", f"note-{uuid.uuid4()}"
    legacy_org, legacy_person, legacy_note = (f"old-{uuid.uuid4()}" for _ in range(3))
    mirror = core_mirror(db_session, _event())

    await mirror.upsert_organization(
        CoreOrganization(
            attio_record_id=org,
            name="Legacy Co",
            avatar_url="https://cdn.example/org.png",
            legacy_attio_id=legacy_org,
        )
    )
    await mirror.upsert_person(
        CorePerson(attio_record_id=person, full_name="Legacy", legacy_attio_id=legacy_person)
    )
    await mirror.upsert_note(
        CoreNote(
            attio_record_id=note,
            note_type="manual",
            content="Legacy",
            noted_at=datetime(2026, 12, 1, tzinfo=UTC),
            legacy_note_id=legacy_note,
        )
    )

    org_row = await db_session.execute(
        text(
            "SELECT avatar_url, legacy_attio_id FROM core.organizations WHERE attio_record_id = :k"
        ),
        {"k": org},
    )
    person_row = await db_session.execute(
        text("SELECT legacy_attio_id FROM core.people WHERE attio_record_id = :k"),
        {"k": person},
    )
    note_row = await db_session.execute(
        text("SELECT legacy_note_id FROM core.notes WHERE attio_record_id = :k"),
        {"k": note},
    )
    assert tuple(org_row.one()) == ("https://cdn.example/org.png", legacy_org)
    assert tuple(person_row.one()) == (legacy_person,)
    assert tuple(note_row.one()) == (legacy_note,)


async def test_a_duplicate_legacy_id_writes_the_row_without_it(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    legacy, second_id = f"old-{uuid.uuid4()}", f"person-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())

    first = await mirror.upsert_person(
        CorePerson(
            attio_record_id=f"person-{uuid.uuid4()}", full_name="First", legacy_attio_id=legacy
        )
    )
    second = await mirror.upsert_person(
        CorePerson(attio_record_id=second_id, full_name="Second", legacy_attio_id=legacy)
    )

    assert (first, second) == (MirrorOutcome.WRITTEN, MirrorOutcome.WRITTEN)
    second_row = await db_session.execute(
        text("SELECT full_name, legacy_attio_id FROM core.people WHERE attio_record_id = :k"),
        {"k": second_id},
    )
    assert tuple(second_row.one()) == ("Second", None)


async def test_a_duplicate_role_legacy_entry_id_writes_the_role_without_it(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    first_entry, second_entry = f"entry-{uuid.uuid4()}", f"entry-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())

    # Core holds one live seller role per organization, so each role gets its own.
    for entry in (first_entry, second_entry):
        org = f"org-{uuid.uuid4()}"
        await mirror.upsert_organization(CoreOrganization(attio_record_id=org, name="Dup Co"))
        outcome = await mirror.upsert_seller_role(
            CoreSellerRole(
                attio_entry_id=entry, organization_attio_id=org, legacy_entry_id="old-dup"
            )
        )
        assert outcome is MirrorOutcome.WRITTEN

    rows = await db_session.execute(
        text(
            "SELECT attio_entry_id, legacy_entry_id FROM core.seller_roles "
            "WHERE attio_entry_id = ANY(:keys)"
        ),
        {"keys": [first_entry, second_entry]},
    )
    assert dict(rows.tuples().all()) == {first_entry: "old-dup", second_entry: None}


async def test_role_legacy_entry_id_is_the_attio_attribute_not_the_entry_id(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    org = f"org-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())
    await mirror.upsert_organization(CoreOrganization(attio_record_id=org, name="Roles Co"))
    buyer, seller, bare = (f"entry-{uuid.uuid4()}" for _ in range(3))

    await mirror.upsert_buyer_role(
        CoreBuyerRole(
            attio_entry_id=buyer,
            organization_attio_id=org,
            legacy_entry_id="old-buyer",
        )
    )
    await mirror.upsert_seller_role(
        CoreSellerRole(
            attio_entry_id=seller, organization_attio_id=org, legacy_entry_id="old-seller"
        )
    )
    bare_org = f"org-{uuid.uuid4()}"
    await mirror.upsert_organization(CoreOrganization(attio_record_id=bare_org, name="Bare Co"))
    await mirror.upsert_buyer_role(
        CoreBuyerRole(attio_entry_id=bare, organization_attio_id=bare_org)
    )

    rows = await db_session.execute(
        text(
            "SELECT attio_entry_id, legacy_entry_id FROM core.buyer_roles "
            "WHERE attio_entry_id = ANY(:keys) ORDER BY attio_entry_id"
        ),
        {"keys": [buyer, bare]},
    )
    assert {row[0]: row[1] for row in rows} == {buyer: "old-buyer", bare: None}
    seller_legacy = (
        await db_session.execute(
            text("SELECT legacy_entry_id FROM core.seller_roles WHERE attio_entry_id = :k"),
            {"k": seller},
        )
    ).scalar_one()
    assert seller_legacy == "old-seller"


async def test_mandate_legacy_attio_id_lands(db_session: AsyncSession, dual_write_on: None) -> None:
    title = f"Stage {uuid.uuid4()}"
    await _seed_ref_stage(db_session, title)
    owner, seller, deal = f"member-{uuid.uuid4()}", f"org-{uuid.uuid4()}", f"deal-{uuid.uuid4()}"
    legacy = f"old-{uuid.uuid4()}"
    await _seed_member(db_session, owner)
    mirror = core_mirror(db_session, _event())
    await mirror.upsert_organization(CoreOrganization(attio_record_id=seller, name="Seller Co"))
    await mirror.upsert_seller_role(
        CoreSellerRole(attio_entry_id=f"entry-{uuid.uuid4()}", organization_attio_id=seller)
    )

    outcome = await mirror.upsert_mandate(
        CoreMandate(
            attio_record_id=deal,
            name="Deal",
            owner_attio_id=owner,
            side="sell",
            client_attio_id=seller,
            stage_title=title,
            legacy_attio_id=legacy,
        )
    )

    assert outcome is MirrorOutcome.WRITTEN
    row = await db_session.execute(
        text("SELECT legacy_attio_id FROM core.mandates WHERE attio_record_id = :k"),
        {"k": deal},
    )
    assert tuple(row.one()) == (legacy,)


async def test_person_roles_land_once_ref_is_seeded(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    prefix = f"pr{uuid.uuid4().hex[:8]}"
    await _seed_person_roles(db_session, prefix)
    person = f"person-{uuid.uuid4()}"

    outcome = await core_mirror(db_session, _event()).upsert_person(
        CorePerson(
            attio_record_id=person,
            full_name="Roled",
            roles=(f"{prefix} founder title", f"{prefix} lp title"),
        )
    )

    assert outcome is MirrorOutcome.WRITTEN
    assert await _role_codes(db_session, person) == [f"{prefix}_founder", f"{prefix}_lp"]


async def test_unseeded_person_role_titles_are_counted_and_the_person_still_writes(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    prefix = f"pr{uuid.uuid4().hex[:8]}"
    await _seed_person_roles(db_session, prefix)
    person = f"person-{uuid.uuid4()}"
    mirror = core_mirror(db_session, _event())

    outcome = await mirror.upsert_person(
        CorePerson(
            attio_record_id=person,
            full_name="Partly roled",
            roles=(f"{prefix} founder title", "Title nobody seeded"),
        )
    )

    assert outcome is MirrorOutcome.WRITTEN
    assert mirror.tally.count(MirrorEntity.PERSON, MirrorOutcome.SKIPPED, OPTION_MAP_MISSING) == 1
    assert await _role_codes(db_session, person) == [f"{prefix}_founder"]


async def test_a_changed_person_role_set_replaces_the_links(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    prefix = f"pr{uuid.uuid4().hex[:8]}"
    await _seed_person_roles(db_session, prefix)
    person = f"person-{uuid.uuid4()}"
    await core_mirror(db_session, _event()).upsert_person(
        CorePerson(
            attio_record_id=person,
            full_name="Moves",
            roles=(f"{prefix} founder title", f"{prefix} lp title"),
        )
    )

    changed_key = f"test:{uuid.uuid4()}"
    outcome = await core_mirror(db_session, _event(changed_key)).upsert_person(
        CorePerson(
            attio_record_id=person,
            full_name="Moves",
            roles=(f"{prefix} lp title", f"{prefix} advisor title"),
        )
    )

    assert outcome is MirrorOutcome.WRITTEN
    assert await _role_codes(db_session, person) == [f"{prefix}_advisor", f"{prefix}_lp"]
    changes = await db_session.execute(
        text(
            "SELECT rc.old_value, rc.new_value FROM audit.record_changes rc "
            "JOIN core.people p ON p.id = rc.record_id "
            "JOIN audit.events e ON e.id = rc.event_id "
            "WHERE p.attio_record_id = :k AND rc.field_code = 'role' "
            "AND e.idempotency_key LIKE :key"
        ),
        {"k": person, "key": f"{changed_key}:%"},
    )
    assert [tuple(row) for row in changes.all()] == [
        (f"{prefix}_founder,{prefix}_lp", f"{prefix}_advisor,{prefix}_lp")
    ]
