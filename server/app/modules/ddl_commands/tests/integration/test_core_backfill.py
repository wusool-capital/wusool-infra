"""The backfill against the real public and core schemas: report rolls back, write
writes once, and a second write adds no rows and no events. Skips without a database.
"""

import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Organization
from app.modules.ddl_commands.scripts import core_backfill as backfill


def _item(**kwargs: Any) -> dict[str, Any]:
    return {"active_until": None, **kwargs}


def _org_record(attio_id: str, name: str) -> dict[str, Any]:
    return {
        "id": {"record_id": attio_id},
        "values": {
            "name": [_item(value=name)],
            "domains": [_item(value="zephyr-backfill-azm184.com")],
        },
    }


class _NoAttio:
    """Notes are not selected in these tests, so Attio is never called."""

    async def post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any]:
        raise AssertionError(f"unexpected Attio call {path}")


async def _count(session: AsyncSession, sql: str, **params: str) -> int:
    return (await session.execute(text(sql), params)).scalar_one()


async def _seed_org(session: AsyncSession, *, removed: bool = False) -> str:
    attio_id = f"org-{uuid.uuid4()}"
    session.add(
        Organization(
            attio_id=attio_id,
            name="Zephyr Backfill",
            raw_attio=_org_record(attio_id, "Zephyr Backfill"),
        )
    )
    await session.flush()
    if removed:
        await session.execute(
            text("UPDATE organizations SET removed_at = now() WHERE attio_id = :id"),
            {"id": attio_id},
        )
    await session.commit()
    return attio_id


async def _run(session: AsyncSession, mode: backfill.Mode, run_id: str) -> backfill.RunResult:
    result = backfill.RunResult(run_id=run_id, mode=mode)
    await backfill.run_backfill(
        session,
        backfill.build_areas(_NoAttio(), result),  # type: ignore[arg-type]
        selected=("organizations",),
        mode=mode,
        run_id=run_id,
        result=result,
    )
    return result


_CORE_ORG = "SELECT count(*) FROM core.organizations WHERE attio_record_id = :id"
_EVENTS = "SELECT count(*) FROM audit.events WHERE idempotency_key LIKE :key"


async def test_report_mode_writes_nothing(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with db_sessionmaker() as session:
        attio_id = await _seed_org(session)
        result = await _run(session, "report", "run-report")
        assert result.counts["organizations:read"] >= 1
        assert await _count(session, _CORE_ORG, id=attio_id) == 0


async def test_write_mode_writes_once_and_a_rerun_adds_nothing(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with db_sessionmaker() as session:
        attio_id = await _seed_org(session)
        first = str(uuid.uuid4())
        await _run(session, "write", first)
        assert await _count(session, _CORE_ORG, id=attio_id) == 1
        assert await _count(session, _EVENTS, key=f"backfill:{first}:%") >= 1
        domain = await _count(
            session,
            "SELECT count(*) FROM core.organization_domains d JOIN core.organizations o "
            "ON o.id = d.organization_id WHERE o.attio_record_id = :id",
            id=attio_id,
        )
        assert domain == 1
        raw = await _count(
            session,
            "SELECT count(*) FROM audit.raw_inputs WHERE source = 'backfill' "
            "AND external_id = :key",
            key=f"attio:{attio_id}",
        )
        assert raw == 1

        second = str(uuid.uuid4())
        await _run(session, "write", second)
        assert await _count(session, _CORE_ORG, id=attio_id) == 1
        assert await _count(session, _EVENTS, key=f"backfill:{second}:%") == 0


async def test_a_row_removed_in_public_is_removed_in_core(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with db_sessionmaker() as session:
        attio_id = await _seed_org(session, removed=True)
        await _run(session, "write", str(uuid.uuid4()))
        removed = await _count(
            session,
            "SELECT count(*) FROM core.organizations WHERE attio_record_id = :id "
            "AND removed_at IS NOT NULL",
            id=attio_id,
        )
        assert removed == 1


async def _run_areas(
    session: AsyncSession, mode: backfill.Mode, run_id: str, areas: tuple[str, ...]
) -> backfill.RunResult:
    result = backfill.RunResult(run_id=run_id, mode=mode)
    await backfill.run_backfill(
        session,
        backfill.build_areas(_NoAttio(), result),  # type: ignore[arg-type]
        selected=areas,
        mode=mode,
        run_id=run_id,
        result=result,
    )
    return result


_ALL_BUT_NOTES = tuple(a for a in backfill.ALL_AREAS if a not in ("notes", "search_lists"))


async def _seed_copies(session: AsyncSession, org_attio_id: str) -> dict[str, str]:
    """One row in each public table the plain copies move."""
    ids = {name: str(uuid.uuid4()) for name in ("tool", "cmd", "feedback", "meeting", "act")}
    await session.execute(
        text(
            "INSERT INTO tool_runs (id, tool, status, started_at, attempt_count, payload, "
            "organization_attio_id, buyer_role_entry_ids, created_at) VALUES (:tool, "
            "'research', 'succeeded', now(), 1, '{}', :org, '{}', now())"
        ),
        {"tool": ids["tool"], "org": org_attio_id},
    )
    await session.execute(
        text(
            "INSERT INTO command_runs (id, command, invoked_via, requested_by, status, "
            "org_attio_id, landed, changed_fields, started_at, created_at) VALUES (:cmd, "
            "'add_seller', 'slack', 'U123', 'succeeded', :org, '{}', '{}', now(), now())"
        ),
        {"cmd": ids["cmd"], "org": org_attio_id},
    )
    await session.execute(
        text(
            "INSERT INTO feedback_submissions (id, category, message, install_id, "
            "app_version, platform, email_sent, created_at) VALUES (:feedback, 'bug', 'hi', "
            "'install-1', '1.0', 'mac', false, now())"
        ),
        {"feedback": ids["feedback"]},
    )
    await session.execute(
        text(
            "INSERT INTO meetings (id, org_id, occurred_at, source, metadata, status, "
            "created_at, transcript, user_notes) VALUES (:meeting, :org, now(), 'in_house', "
            "'{}', 'completed', now(), 'hello', 'note')"
        ),
        {"meeting": ids["meeting"], "org": org_attio_id},
    )
    await session.execute(
        text(
            "INSERT INTO activities (id, subject_type, subject_attio_id, ts, payload, "
            "created_at, event_type, actor_type, source) VALUES (:act, 'Organization', :org, "
            "now(), '{}', now(), 'legacy.thing', 'attio_api_token', 'slack-bot')"
        ),
        {"act": ids["act"], "org": org_attio_id},
    )
    await session.commit()
    return ids


async def test_every_public_table_copies_once_and_a_rerun_adds_nothing(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with db_sessionmaker() as session:
        org = await _seed_org(session)
        ids = await _seed_copies(session, org)
        await _run_areas(session, "write", str(uuid.uuid4()), _ALL_BUT_NOTES)

        core_org = "(SELECT id FROM core.organizations WHERE attio_record_id = :org)"
        assert (
            await _count(
                session,
                f"SELECT count(*) FROM intake.tool_runs WHERE id = :id "
                f"AND organization_id = {core_org}",
                id=ids["tool"],
                org=org,
            )
            == 1
        )
        assert (
            await _count(
                session,
                "SELECT count(*) FROM audit.command_runs WHERE id = :id "
                "AND requested_by_slack_id = 'U123'",
                id=ids["cmd"],
            )
            == 1
        )
        assert (
            await _count(
                session,
                "SELECT count(*) FROM comms.feedback_submissions WHERE id = :id",
                id=ids["feedback"],
            )
            == 1
        )
        meeting = (
            "SELECT count(*) FROM comms.meetings m JOIN comms.meeting_transcripts t "
            "ON t.meeting_id = m.id WHERE m.install_id = 'legacy' "
            "AND m.local_recording_id = :id AND m.status = 'published' "
            "AND m.user_notes = 'note' AND m.raw_input_id IS NOT NULL"
        )
        assert await _count(session, meeting, id=ids["meeting"]) == 1
        activity = (
            "SELECT count(*) FROM audit.events WHERE idempotency_key = 'backfill:activity:' "
            "|| :id AND event_type = 'legacy.thing' AND actor_kind = 'attio' "
            "AND source = 'system'"
        )
        assert await _count(session, activity, id=ids["act"]) == 1

        rerun = await _run_areas(session, "write", str(uuid.uuid4()), _ALL_BUT_NOTES)
        inserted = {k: v for k, v in rerun.counts.items() if k.endswith(":inserted") and v}
        assert inserted == {}


async def test_report_mode_rolls_back_the_copies(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with db_sessionmaker() as session:
        org = await _seed_org(session)
        ids = await _seed_copies(session, org)
        await _run_areas(session, "report", "run-report", _ALL_BUT_NOTES)
        assert (
            await _count(
                session, "SELECT count(*) FROM intake.tool_runs WHERE id = :id", id=ids["tool"]
            )
            == 0
        )


_PR2_AREAS = (
    "mandate_legacy_counts",
    "mandate_materials",
    "mandate_team",
    "engagement_terms",
    "mandate_shortlist_approved_at",
    "person_enrichment",
    "user_access",
    "meetings",
    "meeting_summaries",
)


async def _seed_mandate_details(session: AsyncSession) -> dict[str, str]:
    """A core mandate with its public deal, a person with enrichment, a user and a meeting."""
    tag = uuid.uuid4().hex[:8]
    keys = {
        "deal": f"deal-{tag}",
        "member": f"member-{tag}",
        "person": f"person-{tag}",
        "meeting": str(uuid.uuid4()),
    }
    user_id = (
        await session.execute(
            text(
                "INSERT INTO core.users (attio_workspace_member_id, email, full_name) "
                "VALUES (:member, :email, :name) RETURNING id"
            ),
            {
                "member": keys["member"],
                "email": f"jules-{tag}@example.com",
                "name": f"Jules{tag} X",
            },
        )
    ).scalar_one()
    org_id = (
        await session.execute(
            text("INSERT INTO core.organizations (name) VALUES ('Client Co') RETURNING id")
        )
    ).scalar_one()
    seller_id = (
        await session.execute(
            text("INSERT INTO core.seller_roles (organization_id) VALUES (:org) RETURNING id"),
            {"org": org_id},
        )
    ).scalar_one()
    await session.execute(
        text(
            "INSERT INTO core.mandates (attio_record_id, code_name, name, side, stage_code, "
            "owner_user_id, client_seller_role_id) VALUES (:deal, CAST(:deal AS text), "
            "'Deal', 'sell', 'outreach', :user, :seller)"
        ),
        {"deal": keys["deal"], "user": user_id, "seller": seller_id},
    )
    raw = (
        '{"values": {"shortlist_approved": [{"value": true, "active_until": null, '
        '"active_from": "2026-03-01T10:00:00Z"}]}}'
    )
    await session.execute(
        text(
            "INSERT INTO deals (attio_id, name, teaser_status, nda_status, cim_ready, "
            "universe_constructed, nda_count, fee, assigned_advisor, shortlist_approved, "
            "raw_attio) VALUES (:deal, 'Deal', 'Advisor Review', 'Fully Signed', true, true, 3, "
            "2.5, ARRAY[:advisor], true, CAST(:raw AS jsonb))"
        ),
        {"deal": keys["deal"], "advisor": f"Jules{tag}", "raw": raw},
    )
    await session.execute(
        text("INSERT INTO core.people (attio_record_id, full_name) VALUES (:p, 'Ana')"),
        {"p": keys["person"]},
    )
    await session.execute(
        text(
            "INSERT INTO person (attio_id, name, education) VALUES (:p, 'Ana', "
            '\'[{"school": "LBS"}]\')'
        ),
        {"p": keys["person"]},
    )
    await session.execute(
        text(
            "INSERT INTO users (attio_id, name, access, active) VALUES (:m, 'Jules', 'admin', true)"
        ),
        {"m": keys["member"]},
    )
    summary = (
        '{"notes": [{"topic": "Price", "points": ["Floor at 3.5M", "Revisit later"]}], '
        '"decisions": ["Floor set"], "risks": [], "keywords": ["EBITDA"], '
        '"deal_momentum": "Advanced"}'
    )
    await session.execute(
        text(
            "INSERT INTO meetings (id, occurred_at, source, metadata, status, created_at, "
            "summary_json) VALUES (:m, now(), 'in_house', '{}', 'completed', now(), "
            "CAST(:s AS jsonb))"
        ),
        {"m": keys["meeting"], "s": summary},
    )
    await session.commit()
    return keys


async def test_mandate_details_enrichment_and_summaries_copy_once(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with db_sessionmaker() as session:
        keys = await _seed_mandate_details(session)
        await _run_areas(session, "write", str(uuid.uuid4()), _PR2_AREAS)

        mandate = "(SELECT id FROM core.mandates WHERE attio_record_id = :deal)"
        materials = (
            f"SELECT string_agg(kind_code || '=' || status, ',' ORDER BY kind_code) "
            f"FROM docs.materials WHERE mandate_id = {mandate}"
        )
        got = (await session.execute(text(materials), {"deal": keys["deal"]})).scalar_one()
        assert got == "buyer_universe=approved,cim=approved,client_nda=signed,teaser=drafted"
        for sql in (
            f"SELECT count(*) FROM core.mandate_team WHERE mandate_id = {mandate}",
            f"SELECT count(*) FROM audit.record_changes WHERE record_id = {mandate} "
            "AND field_code = 'team'",
            f"SELECT count(*) FROM docs.engagement_terms WHERE mandate_id = {mandate} "
            "AND agreement_type = 'structured' AND fee_pct = 2.5",
            f"SELECT count(*) FROM audit.events WHERE mandate_id = {mandate} "
            "AND event_type = 'mandate.legacy_counts' AND detail #>> "
            "'{legacy_counts,nda_count}' = '3'",
            f"SELECT count(*) FROM core.mandates WHERE id = {mandate} "
            "AND shortlist_approved_at = '2026-03-01T10:00:00Z'",
        ):
            assert await _count(session, sql, deal=keys["deal"]) == 1, sql
        assert (
            await _count(
                session,
                "SELECT count(*) FROM audit.events WHERE idempotency_key = 'backfill:enrichment:' "
                "|| :p AND raw_input_id IS NOT NULL",
                p=keys["person"],
            )
            == 1
        )
        assert (
            await _count(
                session,
                "SELECT count(*) FROM audit.events WHERE idempotency_key = 'backfill:user_access:' "
                "|| :m AND detail #>> '{legacy_access,access}' = 'admin'",
                m=keys["member"],
            )
            == 1
        )
        items = (
            "SELECT string_agg(i.kind || ':' || i.position || ':' || i.body, '|' "
            "ORDER BY i.kind, i.position) FROM comms.meeting_summary_items i "
            "JOIN comms.meetings m ON m.id = i.meeting_id WHERE m.install_id = 'legacy' "
            "AND m.local_recording_id = :m AND m.deal_momentum = 'Advanced'"
        )
        got = (await session.execute(text(items), {"m": keys["meeting"]})).scalar_one()
        assert (
            got == "decision:1:Floor set|keyword:1:EBITDA|note:1:Floor at 3.5M|note:2:Revisit later"
        )

        rerun = await _run_areas(session, "write", str(uuid.uuid4()), _PR2_AREAS)
        inserted = {k: v for k, v in rerun.counts.items() if k.endswith(":inserted") and v}
        assert inserted == {}


class _ListAttio:
    """Serves the two search lists: Nursery with two entries, PharmaTech empty."""

    def __init__(self, placed_org: str, roleless_org: str) -> None:
        self._entries = [
            {
                "id": {"entry_id": f"entry-{placed_org}"},
                "parent_record_id": {"record_id": placed_org},
                "entry_values": {
                    "outdoor_area": [_item(option={"title": "Yes"})],
                    "multiple_branches": [_item(option={"title": "Unverified"})],
                    "branch_count": [_item(value=3)],
                    "evidence": [_item(value="site visit")],
                },
            },
            {
                "id": {"entry_id": f"entry-{roleless_org}"},
                "parent_record_id": {"record_id": roleless_org},
                "entry_values": {},
            },
        ]

    async def get(self, path: str) -> dict[str, Any]:
        slug = path.split("/")[2]
        if path.endswith("/attributes"):
            return {
                "data": [
                    {"api_slug": "outdoor_area", "title": "Outdoor Area", "type": "select"},
                    {
                        "api_slug": "multiple_branches",
                        "title": "Multiple Branches",
                        "type": "select",
                    },
                    {"api_slug": "subsector", "title": "Subsector", "type": "select"},
                    {"api_slug": "branch_count", "title": "Branch Count", "type": "number"},
                ]
            }
        return {"data": {"id": {"list_id": f"list-{slug}-{id(self)}"}}}

    async def post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any]:
        if "nursery_search" in path and json_body["offset"] == 0:
            return {"data": self._entries}
        return {"data": []}


async def test_search_lists_become_prospect_lists_with_answers(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with db_sessionmaker() as session:
        placed, roleless = f"org-{uuid.uuid4()}", f"org-{uuid.uuid4()}"
        org_id = (
            await session.execute(
                text(
                    "INSERT INTO core.organizations (attio_record_id, name) VALUES (:o, 'Nursery') "
                    "RETURNING id"
                ),
                {"o": placed},
            )
        ).scalar_one()
        await session.execute(
            text("INSERT INTO core.seller_roles (organization_id) VALUES (:o)"), {"o": org_id}
        )
        await session.execute(
            text("INSERT INTO core.organizations (attio_record_id, name) VALUES (:o, 'No role')"),
            {"o": roleless},
        )
        await session.commit()
        client = _ListAttio(placed, roleless)

        async def run() -> backfill.RunResult:
            result = backfill.RunResult(run_id=str(uuid.uuid4()), mode="write")
            await backfill.run_backfill(
                session,
                {},
                selected=("search_lists",),
                mode="write",
                run_id=result.run_id,
                result=result,
                client=client,  # type: ignore[arg-type]
            )
            return result

        first = await run()
        assert [(u.reason) for u in first.unplaced] == ["role_missing:list_entry"]
        answers = (
            await session.execute(
                text(
                    "SELECT string_agg(a.criterion_code || '=' || a.answer, ',' "
                    "ORDER BY a.criterion_code) FROM core.prospect_list_answers a "
                    "JOIN core.prospect_list_entries e ON e.id = a.entry_id "
                    "WHERE e.attio_entry_id = :e AND e.branch_count = 3"
                ),
                {"e": f"entry-{placed}"},
            )
        ).scalar_one()
        assert answers == "multiple_branches=unverified,outdoor_area=yes"
        criteria = await _count(
            session,
            "SELECT count(*) FROM core.prospect_list_criteria c JOIN core.prospect_lists l "
            "ON l.id = c.list_id WHERE l.name = 'Nursery Search'",
        )
        assert criteria == 2

        before = await _count(session, "SELECT count(*) FROM audit.events")
        await run()
        assert await _count(session, "SELECT count(*) FROM audit.events") == before


class _NoNotesAttio:
    """Attio returns no live notes, as for a note already deleted there."""

    async def post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any]:
        return {"data": []}


async def test_a_note_deleted_in_attio_lands_in_core_as_removed(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with db_sessionmaker() as session:
        note_id = f"note-{uuid.uuid4()}"
        await session.execute(
            text(
                "INSERT INTO notes (attio_id, note_type, content, removed_at) "
                "VALUES (:n, 'Manual', 'old call notes', now())"
            ),
            {"n": note_id},
        )
        await session.commit()
        result = backfill.RunResult(run_id=str(uuid.uuid4()), mode="write")
        await backfill.run_backfill(
            session,
            backfill.build_areas(_NoNotesAttio(), result),  # type: ignore[arg-type]
            selected=("notes",),
            mode="write",
            run_id=result.run_id,
            result=result,
        )
        removed = await _count(
            session,
            "SELECT count(*) FROM core.notes WHERE attio_record_id = :n "
            "AND removed_at IS NOT NULL AND content = 'old call notes' AND note_type = 'manual'",
            n=note_id,
        )
        assert removed == 1


async def test_a_meeting_recorder_resolves_to_its_user_or_is_listed(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with db_sessionmaker() as session:
        tag = uuid.uuid4().hex[:8]
        email = f"rec-{tag}@example.com"
        known, unknown = str(uuid.uuid4()), str(uuid.uuid4())
        user_id = (
            await session.execute(
                text(
                    "INSERT INTO core.users (attio_workspace_member_id, email, full_name) "
                    "VALUES (:m, :e, 'Recorder') RETURNING id"
                ),
                {"m": f"member-{tag}", "e": email},
            )
        ).scalar_one()
        for meeting_id, ref in ((known, email), (unknown, f"nobody-{tag}")):
            await session.execute(
                text(
                    "INSERT INTO meetings (id, occurred_at, source, metadata, status, created_at, "
                    "created_by_ref) VALUES (:m, now(), 'in_house', '{}', 'completed', now(), :r)"
                ),
                {"m": meeting_id, "r": ref},
            )
        await session.commit()
        result = await _run_areas(session, "write", str(uuid.uuid4()), ("meetings",))
        recorded = await _count(
            session,
            "SELECT count(*) FROM comms.meetings WHERE install_id = 'legacy' "
            "AND local_recording_id = :m AND recorded_by = :u",
            m=known,
            u=str(user_id),
        )
        assert recorded == 1
        assert f"recorder_unresolved:nobody-{tag}" in {u.reason for u in result.unplaced}


async def _seed_interaction(
    session: AsyncSession, mailbox: str, channel: str, source_id: str, sender: str
) -> None:
    interaction = (
        await session.execute(
            text(
                "INSERT INTO interactions (id, mailbox, channel, source_id, dedupe_key, "
                "occurred_at, direction, thread_id, subject, cancelled, created_at, updated_at) "
                "VALUES (gen_random_uuid(), :mb, :ch, :src, :src, now(), NULL, :thread, 'Hello', "
                "false, now(), now()) RETURNING id"
            ),
            {"mb": mailbox, "ch": channel, "src": source_id, "thread": f"thread-{source_id}"},
        )
    ).scalar_one()
    for email, role in (
        (sender, "from"),
        ("client@acme.com", "to" if channel == "email" else "attendee"),
    ):
        await session.execute(
            text(
                "INSERT INTO interaction_participants (id, interaction_id, email, domain, role, "
                "created_at) VALUES (gen_random_uuid(), :i, :e, split_part(:e, '@', 2), :r, now())"
            ),
            {"i": interaction, "e": email, "r": role},
        )


async def test_email_and_calendar_move_onto_delegated_connections(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with db_sessionmaker() as session:
        jules, ramzy = "Jules@WusoolCapital.com", "ramzy@wusoolcapital.com"
        await session.execute(
            text(
                "INSERT INTO core.users (attio_workspace_member_id, email, full_name) "
                "VALUES (:m, :e, 'Jules') RETURNING id"
            ),
            {"m": f"member-{uuid.uuid4()}", "e": "jules@wusoolcapital.com"},
        )
        tag = uuid.uuid4().hex[:8]
        await _seed_interaction(session, jules, "email", f"msg-{tag}", jules)
        await _seed_interaction(session, jules, "meeting", f"evt-{tag}", jules)
        await _seed_interaction(session, ramzy, "email", f"msg-r-{tag}", ramzy)
        await _seed_interaction(
            session, f"shared-{tag}@acme.com", "email", f"msg-s-{tag}", "x@acme.com"
        )
        await session.execute(
            text(
                "INSERT INTO mailbox_sync_cursors (mailbox, source, cursor, created_at, "
                "updated_at) VALUES (:mb, 'gmail', 'history-42', now(), now())"
            ),
            {"mb": jules},
        )
        await session.commit()

        result = await _run_areas(session, "write", str(uuid.uuid4()), ("email_calendar",))
        reasons = {u.reason for u in result.unplaced}
        assert "user_missing:ramzy@wusoolcapital.com" in reasons
        assert f"mailbox_not_delegated:shared-{tag}@acme.com" in reasons

        connection = (
            "SELECT c.id FROM comms.user_connections c JOIN core.users u ON u.id = c.user_id "
            "WHERE lower(u.email) = 'jules@wusoolcapital.com' AND c.revoked_at IS NULL"
        )
        shape = await _count(
            session,
            f"SELECT count(*) FROM comms.user_connections WHERE id = ({connection}) "
            "AND connector_code = 'google' AND account_label = 'jules@wusoolcapital.com' "
            "AND secret_arn = 'delegated' AND scopes = '' AND status = 'connected'",
        )
        assert shape == 1
        message = (
            f"SELECT count(*) FROM comms.email_messages m JOIN comms.email_threads t "
            f"ON t.id = m.thread_id WHERE t.connection_id = ({connection}) "
            "AND m.gmail_message_id = :src AND m.direction = 'outbound'"
        )
        assert await _count(session, message, src=f"msg-{tag}") == 1
        assert (
            await _count(
                session,
                "SELECT count(*) FROM comms.email_participants p JOIN comms.email_messages m "
                "ON m.id = p.message_id WHERE m.gmail_message_id = :src",
                src=f"msg-{tag}",
            )
            == 2
        )
        assert (
            await _count(
                session,
                "SELECT count(*) FROM comms.calendar_attendees a JOIN comms.calendar_events e "
                "ON e.id = a.event_id WHERE e.google_event_id = :src",
                src=f"evt-{tag}",
            )
            == 2
        )
        assert (
            await _count(
                session,
                f"SELECT count(*) FROM comms.sync_cursors WHERE connection_id = ({connection}) "
                "AND stream = 'gmail' AND cursor = 'history-42'",
            )
            == 1
        )

        rerun = await _run_areas(session, "write", str(uuid.uuid4()), ("email_calendar",))
        inserted = {k: v for k, v in rerun.counts.items() if k.endswith(":inserted") and v}
        assert inserted == {}


async def test_an_existing_live_google_row_is_reused(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with db_sessionmaker() as session:
        user_id = (
            await session.execute(
                text(
                    "INSERT INTO core.users (attio_workspace_member_id, email, full_name) "
                    "VALUES (:m, 'jules@wusoolcapital.com', 'Jules') RETURNING id"
                ),
                {"m": f"member-{uuid.uuid4()}"},
            )
        ).scalar_one()
        existing = (
            await session.execute(
                text(
                    "INSERT INTO comms.user_connections (user_id, connector_code, account_label, "
                    "secret_arn, status, connected_at) VALUES (:u, 'google', "
                    "'jules@wusoolcapital.com', 'delegated', 'connected', now()) RETURNING id"
                ),
                {"u": user_id},
            )
        ).scalar_one()
        tag = uuid.uuid4().hex[:8]
        await _seed_interaction(
            session, "jules@wusoolcapital.com", "email", f"m-{tag}", "x@acme.com"
        )
        await session.commit()

        await _run_areas(session, "write", str(uuid.uuid4()), ("email_calendar",))
        rows = await _count(
            session,
            "SELECT count(*) FROM comms.user_connections WHERE user_id = :u",
            u=str(user_id),
        )
        assert rows == 1
        on_existing = await _count(
            session,
            "SELECT count(*) FROM comms.email_threads WHERE connection_id = :c",
            c=str(existing),
        )
        assert on_existing == 1


async def test_an_ambiguous_advisor_and_a_non_usd_retainer_are_listed(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with db_sessionmaker() as session:
        keys = await _seed_mandate_details(session)
        advisor = (
            await session.execute(
                text("SELECT assigned_advisor[1] FROM deals WHERE attio_id = :d"),
                {"d": keys["deal"]},
            )
        ).scalar_one()
        await session.execute(
            text(
                "INSERT INTO core.users (attio_workspace_member_id, email, full_name) "
                "VALUES (:m, :e, :n)"
            ),
            {
                "m": f"member-{uuid.uuid4()}",
                "e": f"{uuid.uuid4().hex}@example.com",
                "n": f"{advisor} Y",
            },
        )
        await session.execute(
            text(
                'UPDATE deals SET retainer_amount = \'{"amount": 1000, "currency": "EUR"}\' '
                "WHERE attio_id = :d"
            ),
            {"d": keys["deal"]},
        )
        await session.commit()

        result = await _run_areas(
            session, "write", str(uuid.uuid4()), ("mandate_team", "engagement_terms")
        )
        reasons = {(u.key, u.reason) for u in result.unplaced}
        assert (keys["deal"], f"advisor_ambiguous:{advisor}") in reasons
        assert (keys["deal"], "invalid_value:retainer_currency") in reasons
        team = await _count(
            session,
            "SELECT count(*) FROM core.mandate_team t JOIN core.mandates m ON m.id = t.mandate_id "
            "WHERE m.attio_record_id = :d",
            d=keys["deal"],
        )
        assert team == 0


async def test_a_fractional_fee_becomes_a_percent_and_is_listed(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with db_sessionmaker() as session:
        keys = await _seed_mandate_details(session)
        await session.execute(
            text("UPDATE deals SET fee = 0.03 WHERE attio_id = :d"), {"d": keys["deal"]}
        )
        await session.commit()
        result = await _run_areas(session, "write", str(uuid.uuid4()), ("engagement_terms",))
        assert (keys["deal"], "inferred_value:fee_from_fraction=0.03") in {
            (u.key, u.reason) for u in result.unplaced
        }
        assert (
            await _count(
                session,
                "SELECT count(*) FROM docs.engagement_terms t JOIN core.mandates m "
                "ON m.id = t.mandate_id WHERE m.attio_record_id = :d AND t.fee_pct = 3",
                d=keys["deal"],
            )
            == 1
        )
