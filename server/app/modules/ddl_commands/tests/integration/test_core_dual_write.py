"""The dual-write path end to end: webhook syncs, batch resync, deletion
reconciliation and the gap report, against the real public and core schemas.
Each test runs in a rolled-back transaction and skips without a reachable database.
"""

import json
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Organization
from app.modules.attio import WebhookActor, WebhookEvent
from app.modules.crm import (
    CoreBuyerRole,
    CoreOrganization,
    CorePerson,
    CoreUser,
    MirrorEvent,
    MirrorOutcome,
    MirrorTally,
    core_mirror,
)
from app.modules.crm.config import get_settings as get_crm_settings
from app.modules.ddl_commands.persistence import attio_sync as upsert
from app.modules.ddl_commands.persistence.core_projection import BatchMirror, project_organization
from app.modules.ddl_commands.scripts import attio_sync_full_resync as resync
from app.modules.ddl_commands.scripts.core_gap_report import build_report

_KEY_SQL = "SELECT count(*) FROM audit.events WHERE idempotency_key LIKE :key"


@pytest.fixture
def dual_write_on(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("CRM_CORE_DUAL_WRITE", "true")
    get_crm_settings.cache_clear()
    yield
    get_crm_settings.cache_clear()


def _item(**kwargs: Any) -> dict[str, Any]:
    return {"active_until": None, **kwargs}


def _event(event_id: str = "record.updated") -> WebhookEvent:
    return WebhookEvent(
        event_type="record.updated",
        actor=WebhookActor(type="workspace-member", id="member-1"),
        raw=f'{{"event":"{event_id}","nonce":"{uuid.uuid4()}"}}'.encode(),
    )


class _Client:
    """Serves canned Attio GETs by path, and canned list pages for entries."""

    def __init__(self, get_responses: dict[str, dict[str, Any]]) -> None:
        self._get = get_responses
        self._pages: dict[str, list[list[dict[str, Any]]]] = {}

    def add_entry_pages(self, list_slug: str, pages: list[list[dict[str, Any]]]) -> None:
        self._pages[list_slug] = pages

    async def get(self, path: str) -> dict[str, Any]:
        return self._get[path]

    async def post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any]:
        pages = self._pages.get(path.split("/")[2], [])
        index = json_body["offset"] // json_body["limit"]
        return {"data": pages[index] if index < len(pages) else []}

    async def patch(self, path: str, json_body: dict[str, Any]) -> dict[str, Any]:
        return {}


def _org_record(attio_id: str, name: str) -> dict[str, Any]:
    return {
        "id": {"record_id": attio_id},
        "values": {"name": [_item(value=name)], "hq_country": [_item(value="AE")]},
    }


async def _count(session: AsyncSession, sql: str, **params: str) -> int:
    return (await session.execute(text(sql), params)).scalar_one()


async def test_webhook_org_and_buyer_role_land_in_both_schemas(
    monkeypatch: pytest.MonkeyPatch,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    dual_write_on: None,
) -> None:
    monkeypatch.setattr(upsert, "get_sessionmaker", lambda: db_sessionmaker)
    org_id, entry_id = f"org-{uuid.uuid4()}", f"entry-{uuid.uuid4()}"
    client = _Client(
        {
            f"/objects/organizations/records/{org_id}": {"data": _org_record(org_id, "Zephyr")},
            f"/lists/buyer_role/entries/{entry_id}": {
                "data": {
                    "id": {"entry_id": entry_id},
                    "parent_record_id": {"record_id": org_id},
                    "created_at": "2024-01-01T00:00:00Z",
                    "entry_values": {"model": [_item(option={"title": "Financial"})]},
                }
            },
        }
    )
    client.add_entry_pages(
        "buyer_role",
        [
            [
                {
                    "id": {"entry_id": entry_id},
                    "parent_record_id": {"record_id": org_id},
                    "created_at": "2024-01-01T00:00:00Z",
                    "entry_values": {"model": [_item(option={"title": "Financial"})]},
                }
            ]
        ],
    )
    event = _event()

    await upsert.sync_organization(client, org_id, event)
    await upsert.sync_buyer_role(client, entry_id, event)

    async with db_sessionmaker() as session:
        assert (
            await _count(
                session, "SELECT count(*) FROM organizations WHERE attio_id = :k", k=org_id
            )
            == 1
        )
        assert (
            await _count(
                session,
                "SELECT count(*) FROM core.organizations "
                "WHERE attio_record_id = :k AND name = 'Zephyr'",
                k=org_id,
            )
            == 1
        )
        assert (
            await _count(
                session,
                "SELECT count(*) FROM core.buyer_roles b "
                "JOIN core.organizations o ON o.id = b.organization_id "
                "WHERE b.attio_entry_id = :k AND o.attio_record_id = :org",
                k=entry_id,
                org=org_id,
            )
            == 1
        )


async def test_a_redelivered_event_writes_nothing_new(
    monkeypatch: pytest.MonkeyPatch,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    dual_write_on: None,
) -> None:
    monkeypatch.setattr(upsert, "get_sessionmaker", lambda: db_sessionmaker)
    org_id = f"org-{uuid.uuid4()}"
    client = _Client(
        {f"/objects/organizations/records/{org_id}": {"data": _org_record(org_id, "Stable")}}
    )
    event = _event()
    await upsert.sync_organization(client, org_id, event)

    async with db_sessionmaker() as session:
        changes_before = await _count(session, "SELECT count(*) FROM audit.record_changes")
    await upsert.sync_organization(client, org_id, event)

    async with db_sessionmaker() as session:
        assert await _count(session, "SELECT count(*) FROM audit.record_changes") == changes_before


async def test_deal_skips_in_core_while_public_still_commits(
    monkeypatch: pytest.MonkeyPatch,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    dual_write_on: None,
) -> None:
    monkeypatch.setattr(upsert, "get_sessionmaker", lambda: db_sessionmaker)
    deal_id = f"deal-{uuid.uuid4()}"
    client = _Client(
        {
            f"/objects/deal/records/{deal_id}": {
                "data": {
                    "id": {"record_id": deal_id},
                    "values": {
                        "deal_name": [_item(value="Deal X")],
                        "deal_stage": [_item(status={"title": "Unmapped stage"})],
                    },
                }
            }
        }
    )

    await upsert.sync_deal(client, deal_id, _event())

    async with db_sessionmaker() as session:
        assert (
            await _count(session, "SELECT count(*) FROM deals WHERE attio_id = :k", k=deal_id) == 1
        )
        assert (
            await _count(
                session, "SELECT count(*) FROM core.mandates WHERE attio_record_id = :k", k=deal_id
            )
            == 0
        )


async def test_batch_upsert_records_an_event_for_each_row(
    monkeypatch: pytest.MonkeyPatch,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    dual_write_on: None,
) -> None:
    monkeypatch.setattr(upsert, "get_sessionmaker", lambda: db_sessionmaker)
    first, second = f"org-{uuid.uuid4()}", f"org-{uuid.uuid4()}"
    records = [_org_record(first, "Batch One"), _org_record(second, "Batch Two")]
    rows = [dict(upsert._organization_batch_params(r, set())) for r in records]
    cores = [project_organization(upsert._organization_batch_params(r, set())) for r in records]
    key = f"resync:{uuid.uuid4()}:organizations:1"
    tally = MirrorTally()

    ok, failed, _ = await upsert.upsert_batch_with_retry(
        Organization,
        rows,
        "page 1/1",
        cores=list(cores),
        batch=BatchMirror(
            event=MirrorEvent(actor_kind="attio", source="attio", idempotency_key=key), tally=tally
        ),
    )

    assert (ok, failed) == (2, 0)
    assert tally.count(_entity("organization"), MirrorOutcome.WRITTEN) == 2
    async with db_sessionmaker() as session:
        assert await _count(session, _KEY_SQL, key=f"{key}:%") == 2
        assert (
            await _count(
                session,
                "SELECT count(*) FROM core.organizations WHERE attio_record_id IN (:a, :b)",
                a=first,
                b=second,
            )
            == 2
        )


async def test_removal_is_mirrored_on_reconcile(
    monkeypatch: pytest.MonkeyPatch,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    dual_write_on: None,
) -> None:
    monkeypatch.setattr(upsert, "get_sessionmaker", lambda: db_sessionmaker)
    monkeypatch.setattr(resync, "get_sessionmaker", lambda: db_sessionmaker)
    gone, kept = f"org-{uuid.uuid4()}", f"org-{uuid.uuid4()}"
    client = _Client(
        {
            f"/objects/organizations/records/{gone}": {"data": _org_record(gone, "Gone")},
            f"/objects/organizations/records/{kept}": {"data": _org_record(kept, "Kept")},
        }
    )
    await upsert.sync_organization(client, gone, _event())
    await upsert.sync_organization(client, kept, _event())
    live_ids = {kept}

    failures = await resync._reconcile_deletions(
        "organizations", live_ids, resync._RunMirror(str(uuid.uuid4()))
    )

    assert failures == 0
    async with db_sessionmaker() as session:
        removed_in_core = await _count(
            session,
            "SELECT count(*) FROM core.organizations "
            "WHERE attio_record_id = :k AND removed_at IS NOT NULL",
            k=gone,
        )
        kept_in_core = await _count(
            session,
            "SELECT count(*) FROM core.organizations "
            "WHERE attio_record_id = :k AND removed_at IS NULL",
            k=kept,
        )
    assert (removed_in_core, kept_in_core) == (1, 1)


async def test_gap_report_flags_a_core_row_with_no_public_twin(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    orphan = f"org-{uuid.uuid4()}"
    await core_mirror(
        db_session,
        MirrorEvent(actor_kind="system", source="engine", idempotency_key=f"t:{uuid.uuid4()}"),
    ).upsert_organization(project_organization(_params(orphan)))

    report = await build_report(db_session, threshold=0)

    organizations = next(e for e in report.entities if e.entity == "organizations")
    assert organizations.orphan_in_core >= 1
    assert report.passed is False


async def test_gap_report_lists_a_deal_with_no_usable_owner_as_expected(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    deal = f"deal-{uuid.uuid4()}"
    await db_session.execute(
        text(
            "INSERT INTO deals (attio_id, name, raw_attio) VALUES (:id, 'Ownerless', "
            "CAST(:raw AS jsonb))"
        ),
        {
            "id": deal,
            "raw": '{"values": {"created_by": [{"referenced_actor_type": "api-token", '
            '"referenced_actor_id": "token-1"}]}}',
        },
    )

    report = await build_report(db_session, threshold=0)

    deals = next(e for e in report.entities if e.entity == "deals")
    assert deal not in deals.sample_keys
    assert deals.expected_missing >= 1


async def test_flag_off_writes_nothing_to_core(
    monkeypatch: pytest.MonkeyPatch,
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    monkeypatch.setenv("CRM_CORE_DUAL_WRITE", "false")
    get_crm_settings.cache_clear()
    monkeypatch.setattr(upsert, "get_sessionmaker", lambda: db_sessionmaker)
    org_id = f"org-{uuid.uuid4()}"
    client = _Client(
        {f"/objects/organizations/records/{org_id}": {"data": _org_record(org_id, "Quiet")}}
    )

    await upsert.sync_organization(client, org_id, _event())

    async with db_sessionmaker() as session:
        assert (
            await _count(
                session, "SELECT count(*) FROM organizations WHERE attio_id = :k", k=org_id
            )
            == 1
        )
        assert (
            await _count(
                session,
                "SELECT count(*) FROM core.organizations WHERE attio_record_id = :k",
                k=org_id,
            )
            == 0
        )
    get_crm_settings.cache_clear()


def _params(attio_id: str) -> Any:  # noqa: ANN401 - the typed OrganizationParams, built from a raw record
    return upsert._organization_batch_params(_org_record(attio_id, "Orphan"), set())


def _entity(value: str) -> Any:  # noqa: ANN401 - a MirrorEntity member
    from app.modules.crm import MirrorEntity

    return MirrorEntity(value)


async def _seed_sector(session: AsyncSession, prefix: str) -> None:
    await session.execute(
        text("INSERT INTO ref.sectors (code, label) VALUES (:code, :label)"),
        {"code": f"{prefix}_sector", "label": f"{prefix} sector"},
    )
    await session.execute(
        text(
            "INSERT INTO ref.attio_option_map "
            "(attio_parent, attio_attribute, attio_option_title, ref_table, ref_code) "
            "VALUES ('organizations', 'sector_focus', :title, 'ref.sectors', :code), "
            "('buyer_role', 'target_vertical', :title, 'ref.sectors', :code)"
        ),
        {"title": f"{prefix} title", "code": f"{prefix}_sector"},
    )


async def test_gap_report_flags_a_link_mismatch_and_ignores_unresolved_titles(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    prefix = f"gap{uuid.uuid4().hex[:8]}"
    await _seed_sector(db_session, prefix)
    linked = f"org-{uuid.uuid4()}"
    unknown = f"org-{uuid.uuid4()}"
    await db_session.execute(
        text(
            "INSERT INTO organizations (attio_id, name, sector_focus) "
            "VALUES (:id, 'Linked', CAST(ARRAY[:title] AS text[]))"
        ),
        {"id": linked, "title": f"{prefix} title"},
    )
    await db_session.execute(
        text(
            "INSERT INTO organizations (attio_id, name, sector_focus) "
            "VALUES (:id, 'Unknown', CAST(ARRAY['No such title'] AS text[]))"
        ),
        {"id": unknown},
    )
    mirror = core_mirror(
        db_session,
        MirrorEvent(actor_kind="system", source="engine", idempotency_key=f"t:{uuid.uuid4()}"),
    )
    await mirror.upsert_organization(CoreOrganization(attio_record_id=linked, name="Linked"))
    await mirror.upsert_organization(CoreOrganization(attio_record_id=unknown, name="Unknown"))

    report = await build_report(db_session, threshold=0)

    organizations = next(g for g in report.links if g.entity == "organizations")
    assert linked in organizations.sample_keys
    assert unknown not in organizations.sample_keys
    sample = next(x for x in organizations.samples if x.key == linked)
    assert (sample.public, sample.core) == ((f"{prefix}_sector",), ())
    assert organizations.unresolved_titles >= 1
    assert report.passed is False


async def test_gap_report_flags_a_buyer_sector_that_core_does_not_carry(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    prefix = f"gap{uuid.uuid4().hex[:8]}"
    await _seed_sector(db_session, prefix)
    org = f"org-{uuid.uuid4()}"
    entry = f"entry-{uuid.uuid4()}"
    await db_session.execute(
        text("INSERT INTO organizations (attio_id, name) VALUES (:id, 'Buyer Org')"),
        {"id": org},
    )
    await db_session.execute(
        text(
            "INSERT INTO buyer_roles (legacy_entry_id, org_attio_id, target_vertical) "
            "VALUES (:entry, :org, :title)"
        ),
        {"entry": entry, "org": org, "title": f"{prefix} title"},
    )
    await core_mirror(
        db_session,
        MirrorEvent(actor_kind="system", source="engine", idempotency_key=f"t:{uuid.uuid4()}"),
    ).upsert_organization(CoreOrganization(attio_record_id=org, name="Buyer Org"))
    await core_mirror(
        db_session,
        MirrorEvent(actor_kind="system", source="engine", idempotency_key=f"t:{uuid.uuid4()}"),
    ).upsert_buyer_role(CoreBuyerRole(attio_entry_id=entry, organization_attio_id=org))

    report = await build_report(db_session, threshold=0)

    buyers = next(g for g in report.links if g.entity == "buyer_roles")
    assert entry in buyers.sample_keys


async def _seed_person_roles(session: AsyncSession, prefix: str) -> None:
    """Two person roles and the Attio `role` titles that map to them."""
    for code in ("founder", "lp"):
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


async def test_webhook_person_roles_and_legacy_ids_land_in_core(
    monkeypatch: pytest.MonkeyPatch,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    dual_write_on: None,
) -> None:
    monkeypatch.setattr(upsert, "get_sessionmaker", lambda: db_sessionmaker)
    prefix = f"pr{uuid.uuid4().hex[:8]}"
    async with db_sessionmaker() as session:
        await _seed_person_roles(session, prefix)
        await session.commit()
    org_id, person_id = f"org-{uuid.uuid4()}", f"person-{uuid.uuid4()}"
    client = _Client(
        {
            f"/objects/organizations/records/{org_id}": {
                "data": {
                    "id": {"record_id": org_id},
                    "values": {
                        "name": [_item(value="Avatar Co")],
                        "avatar_url": [_item(value="https://cdn.example/avatar.png")],
                        "legacy_attio_id": [_item(value="old-org")],
                    },
                }
            },
            f"/objects/person/records/{person_id}": {
                "data": {
                    "id": {"record_id": person_id},
                    "values": {
                        "name": [_item(value="Jane")],
                        "role": [
                            _item(option={"title": f"{prefix} founder title"}),
                            _item(option={"title": f"{prefix} lp title"}),
                        ],
                        "job_title": [_item(value="CEO")],
                        "legacy_attio_id": [_item(value="old-person")],
                    },
                }
            },
        }
    )
    event = _event()

    await upsert.sync_organization(client, org_id, event)
    await upsert.sync_person(client, person_id, event)

    async with db_sessionmaker() as session:
        org = await session.execute(
            text(
                "SELECT avatar_url, legacy_attio_id FROM core.organizations "
                "WHERE attio_record_id = :k"
            ),
            {"k": org_id},
        )
        assert tuple(org.one()) == ("https://cdn.example/avatar.png", "old-org")
        person = await session.execute(
            text("SELECT legacy_attio_id FROM core.people WHERE attio_record_id = :k"),
            {"k": person_id},
        )
        assert person.scalar_one() == "old-person"
        codes = await session.execute(
            text(
                "SELECT j.role_code FROM core.person_roles j "
                "JOIN core.people p ON p.id = j.person_id WHERE p.attio_record_id = :k "
                "ORDER BY j.role_code"
            ),
            {"k": person_id},
        )
        assert list(codes.scalars().all()) == [f"{prefix}_founder", f"{prefix}_lp"]


async def test_webhook_buyer_role_legacy_entry_id_is_the_attribute_not_the_entry(
    monkeypatch: pytest.MonkeyPatch,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    dual_write_on: None,
) -> None:
    monkeypatch.setattr(upsert, "get_sessionmaker", lambda: db_sessionmaker)
    org_id, entry_id = f"org-{uuid.uuid4()}", f"entry-{uuid.uuid4()}"
    entry = {
        "id": {"entry_id": entry_id},
        "parent_record_id": {"record_id": org_id},
        "created_at": "2024-01-01T00:00:00Z",
        "entry_values": {
            "model": [_item(option={"title": "Financial"})],
            "legacy_entry_id": [_item(value="old-entry-42")],
        },
    }
    client = _Client(
        {
            f"/objects/organizations/records/{org_id}": {"data": _org_record(org_id, "Entry Co")},
            f"/lists/buyer_role/entries/{entry_id}": {"data": entry},
        }
    )
    client.add_entry_pages("buyer_role", [[entry]])
    event = _event()

    await upsert.sync_organization(client, org_id, event)
    await upsert.sync_buyer_role(client, entry_id, event)

    async with db_sessionmaker() as session:
        core_legacy = await session.execute(
            text("SELECT legacy_entry_id FROM core.buyer_roles WHERE attio_entry_id = :k"),
            {"k": entry_id},
        )
        assert core_legacy.scalar_one() == "old-entry-42"
        public_key = await session.execute(
            text("SELECT count(*) FROM buyer_roles WHERE legacy_entry_id = :k"),
            {"k": entry_id},
        )
        assert public_key.scalar_one() == 1


async def test_gap_report_flags_a_person_role_that_core_does_not_carry(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    prefix = f"gap{uuid.uuid4().hex[:8]}"
    await _seed_person_roles(db_session, prefix)
    missing, matching = f"person-{uuid.uuid4()}", f"person-{uuid.uuid4()}"
    for person, role in (
        (missing, f"{prefix} founder title, {prefix} lp title"),
        (matching, f"{prefix} founder title"),
    ):
        await db_session.execute(
            text("INSERT INTO person (attio_id, name, role) VALUES (:id, 'Roled', :role)"),
            {"id": person, "role": role},
        )
    mirror = core_mirror(
        db_session,
        MirrorEvent(actor_kind="system", source="engine", idempotency_key=f"t:{uuid.uuid4()}"),
    )
    await mirror.upsert_person(CorePerson(attio_record_id=missing, full_name="Roled"))
    await mirror.upsert_person(
        CorePerson(attio_record_id=matching, full_name="Roled", roles=(f"{prefix} founder title",))
    )

    report = await build_report(db_session, threshold=0)

    people = next(g for g in report.links if g.entity == "person")
    assert missing in people.sample_keys
    assert matching not in people.sample_keys


async def test_a_core_write_the_database_refuses_still_commits_the_public_row(
    monkeypatch: pytest.MonkeyPatch,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    dual_write_on: None,
) -> None:
    # The 2026-12-04 prod failure: a missing grant aborted the whole webhook sync.
    monkeypatch.setattr(upsert, "get_sessionmaker", lambda: db_sessionmaker)
    async with db_sessionmaker() as session:
        await session.execute(text("RESET ROLE"))
        await session.execute(text("REVOKE DELETE ON core.person_emails FROM wusool_app"))
        await session.execute(text("SET LOCAL ROLE wusool_app"))
        await session.commit()
    person_id = f"person-{uuid.uuid4()}"
    client = _Client(
        {
            f"/objects/person/records/{person_id}": {
                "data": {
                    "id": {"record_id": person_id},
                    "values": {
                        "name": [_item(value="Refused Jane")],
                        "email": [_item(value="refused.jane@example.com")],
                    },
                }
            }
        }
    )

    await upsert.sync_person(client, person_id, _event())

    async with db_sessionmaker() as session:
        public = await session.execute(
            text("SELECT name FROM person WHERE attio_id = :k"), {"k": person_id}
        )
        assert public.scalar_one() == "Refused Jane"
        core = await session.execute(
            text("SELECT count(*) FROM core.people WHERE attio_record_id = :k"), {"k": person_id}
        )
        assert core.scalar_one() == 0


@pytest.mark.parametrize(
    ("actor_type", "known_member", "expected_kind"),
    [
        pytest.param("workspace-member", True, "user", id="known member"),
        pytest.param("workspace-member", False, "attio", id="unknown member"),
        pytest.param("api-token", True, "attio", id="api token"),
    ],
)
async def test_a_webhook_event_names_the_member_who_edited_in_attio(
    monkeypatch: pytest.MonkeyPatch,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    dual_write_on: None,
    actor_type: str,
    known_member: bool,
    expected_kind: str,
) -> None:
    monkeypatch.setattr(upsert, "get_sessionmaker", lambda: db_sessionmaker)
    member = f"member-{uuid.uuid4()}"
    if known_member:
        async with db_sessionmaker() as session:
            await core_mirror(
                session, MirrorEvent(actor_kind="system", source="engine")
            ).upsert_user(
                CoreUser(
                    attio_workspace_member_id=member,
                    email=f"{uuid.uuid4().hex}@acme.com",
                    full_name="Editor",
                    is_active=True,
                )
            )
            await session.commit()
    org_id = f"org-{uuid.uuid4()}"
    client = _Client(
        {f"/objects/organizations/records/{org_id}": {"data": _org_record(org_id, "Attributed")}}
    )
    event = WebhookEvent(
        event_type="record.updated",
        actor=WebhookActor(type=actor_type, id=member),
        raw=f'{{"nonce":"{uuid.uuid4()}"}}'.encode(),
    )

    await upsert.sync_organization(client, org_id, event)

    async with db_sessionmaker() as session:
        row = (
            await session.execute(
                text(
                    "SELECT e.actor_kind, u.attio_workspace_member_id FROM audit.events e "
                    "JOIN core.organizations o ON o.id = e.organization_id "
                    "LEFT JOIN core.users u ON u.id = e.actor_user_id "
                    "WHERE o.attio_record_id = :k"
                ),
                {"k": org_id},
            )
        ).one()
    assert tuple(row) == (expected_kind, member if expected_kind == "user" else None)


def _mirror(session: AsyncSession) -> Any:  # noqa: ANN401 - the CoreMirrorPort
    return core_mirror(
        session,
        MirrorEvent(actor_kind="system", source="engine", idempotency_key=f"t:{uuid.uuid4()}"),
    )


async def test_gap_report_lists_an_inactive_duplicate_role_as_expected(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    org, entry = f"org-{uuid.uuid4()}", f"entry-{uuid.uuid4()}"
    await db_session.execute(
        text("INSERT INTO organizations (attio_id, name) VALUES (:id, 'Dup Org')"), {"id": org}
    )
    await db_session.execute(
        text(
            "INSERT INTO buyer_roles (legacy_entry_id, org_attio_id, is_active) "
            "VALUES (:entry, :org, false)"
        ),
        {"entry": entry, "org": org},
    )
    await _mirror(db_session).upsert_organization(
        CoreOrganization(attio_record_id=org, name="Dup Org")
    )

    report = await build_report(db_session, threshold=0)

    buyers = next(e for e in report.entities if e.entity == "buyer_roles")
    assert entry not in buyers.sample_keys
    assert buyers.expected_missing >= 1


async def test_gap_report_lists_a_deal_whose_client_has_no_role_as_expected(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    member, seller, deal = (f"{k}-{uuid.uuid4()}" for k in ("member", "seller", "deal"))
    title = f"Stage {uuid.uuid4().hex[:8]}"
    await db_session.execute(
        text(
            "INSERT INTO ref.attio_stage_map "
            "(attio_stage_title, stage_code, status_code, is_canonical) "
            "VALUES (:title, 'lead', NULL, false)"
        ),
        {"title": title},
    )
    await _mirror(db_session).upsert_user(
        CoreUser(
            attio_workspace_member_id=member,
            email=f"{uuid.uuid4().hex}@acme.com",
            full_name="Owner",
            is_active=True,
        )
    )
    await db_session.execute(
        text(
            "INSERT INTO deals (attio_id, name, stage, raw_attio) "
            "VALUES (:id, 'No role', :stage, CAST(:raw AS jsonb))"
        ),
        {
            "id": deal,
            "stage": title,
            # Created by a known member, so only the missing seller role leaves it out.
            "raw": json.dumps(
                {
                    "values": {
                        "seller_id": [{"target_record_id": seller}],
                        "created_by": [
                            {
                                "referenced_actor_type": "workspace-member",
                                "referenced_actor_id": member,
                            }
                        ],
                    }
                }
            ),
        },
    )

    report = await build_report(db_session, threshold=0)

    deals = next(e for e in report.entities if e.entity == "deals")
    assert deal not in deals.sample_keys
    assert deals.expected_missing >= 1


async def test_gap_report_lists_a_domain_another_organization_holds_as_expected(
    db_session: AsyncSession, dual_write_on: None
) -> None:
    holder, other = f"org-{uuid.uuid4()}", f"org-{uuid.uuid4()}"
    domain = f"d{uuid.uuid4().hex[:10]}.com"
    for org in (holder, other):
        await db_session.execute(
            text(
                "INSERT INTO organizations (attio_id, name, domains) "
                "VALUES (:id, 'Same', CAST(ARRAY[:domain] AS text[]))"
            ),
            {"id": org, "domain": domain},
        )
    mirror = _mirror(db_session)
    await mirror.upsert_organization(
        CoreOrganization(attio_record_id=holder, name="Same", domains=(domain,))
    )
    await mirror.upsert_organization(CoreOrganization(attio_record_id=other, name="Same"))

    report = await build_report(db_session, threshold=0)

    organizations = next(e for e in report.entities if e.entity == "organizations")
    assert other not in organizations.sample_keys
    assert organizations.expected_field_mismatch >= 1
