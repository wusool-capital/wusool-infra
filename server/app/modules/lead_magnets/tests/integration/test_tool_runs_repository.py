"""The write-ahead ledger against a real Postgres.

These exist for the ordering trap above all: `tool_runs`' subject columns
are foreign keys into the Attio→Postgres mirror, and at the moment an Attio
write returns, those rows exist only in Attio. A naive `finish()` FK-violates
on every genuinely new lead — the exact case the ledger exists to survive.
"""

from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text

import app.modules.activities.persistence.recorder as recorder_module
from app.models.activity import Activity
from app.models.seller_role import SellerRole
from app.models.tool_run import ToolRun
from app.modules.lead_magnets.domain.shared.tool_run import SubjectRefs
from app.modules.lead_magnets.persistence.report_sync_jobs import ReportSyncJobsRepository
from app.modules.lead_magnets.persistence.tool_runs_repository import ToolRunsRepository


def _key() -> str:
    return f"f@acme.com|acme.com|{uuid4()}"


async def _row(session, run_id) -> ToolRun:
    return (await session.execute(select(ToolRun).where(ToolRun.id == run_id))).scalar_one()


async def test_start_records_the_submission_before_anything_else(db_session) -> None:
    repo = ToolRunsRepository(db_session)
    run_id = await repo.start(
        tool="readiness",
        payload={"email": "f@acme.com", "answers": {"q1": 3}},
        idempotency_key=_key(),
    )
    row = await _row(db_session, run_id)
    assert row.status == "running"
    # The whole point: the lead is on disk with no subject resolved yet.
    assert row.organization_attio_id is None
    assert row.person_attio_id is None
    assert row.payload["answers"] == {"q1": 3}
    assert row.attempt_count == 1


async def test_repeat_submissions_each_get_their_own_row(db_session) -> None:
    """No blocking, no overwrite: a genuinely new submission — its own
    distinct `submission_id` — always gets a fresh row, even for the same
    client and tool."""
    repo = ToolRunsRepository(db_session)
    key = _key()
    first = await repo.start(
        tool="readiness", payload={"n": 1, "submission_id": "s1"}, idempotency_key=key
    )
    second = await repo.start(
        tool="readiness", payload={"n": 2, "submission_id": "s2"}, idempotency_key=key
    )

    assert first != second
    assert (await _row(db_session, first)).payload["n"] == 1
    assert (await _row(db_session, second)).payload["n"] == 2


async def test_an_exact_retry_of_the_same_submission_reuses_the_row(db_session) -> None:
    """The one exception to append-only: a retried POST of the identical
    request (same `submission_id`) must not spawn a second row and
    reprocess the whole pipeline — that would re-send every email and,
    for readiness, re-bill Bedrock."""
    repo = ToolRunsRepository(db_session)
    key = _key()
    first = await repo.start(
        tool="readiness", payload={"n": 1, "submission_id": "s1"}, idempotency_key=key
    )
    second = await repo.start(
        tool="readiness", payload={"n": 2, "submission_id": "s1"}, idempotency_key=key
    )

    assert first == second
    # The original payload wins; the retry does not overwrite it.
    assert (await _row(db_session, first)).payload["n"] == 1


async def test_a_shared_submission_id_across_tools_does_not_collapse(db_session) -> None:
    """`idempotency_key` no longer carries the tool, so the retry-lookup
    must check `tool` explicitly — otherwise two different tools that
    happen to reuse the same `submission_id` for the same client would be
    wrongly treated as the same retry and share a row."""
    repo = ToolRunsRepository(db_session)
    key = _key()
    first = await repo.start(
        tool="benchmark", payload={"n": 1, "submission_id": "shared"}, idempotency_key=key
    )
    second = await repo.start(
        tool="valuation", payload={"n": 2, "submission_id": "shared"}, idempotency_key=key
    )

    assert first != second


async def test_concurrent_exact_retries_still_yield_one_row() -> None:
    """The select-then-insert version of the retry-collapse check could
    let two truly simultaneous retries each miss the other and both
    insert. `uq_tool_runs_tool_submission_id` (`app/models/tool_run.py`)
    makes `start()` a single atomic `INSERT ... ON CONFLICT`, so this must
    hold even under real concurrency, not just sequentially.

    Deliberately does not use the `db_session` fixture — that binds every
    session to one connection via savepoints, so two gathered calls would
    serialize on that connection and the race this test exists to rule out
    could never actually occur. This needs two real connections and real
    commits, hence the manual cleanup.
    """
    import asyncio

    from app.modules.lead_magnets.persistence.database import get_sessionmaker

    sessionmaker = get_sessionmaker()
    submission_id = f"concurrent-{uuid4()}"
    key = _key()

    async def _start() -> object:
        async with sessionmaker() as session:
            run_id = await ToolRunsRepository(session).start(
                tool="benchmark",
                payload={"submission_id": submission_id},
                idempotency_key=key,
            )
            await session.commit()
            return run_id

    try:
        async with sessionmaker() as probe:
            await probe.execute(select(ToolRun.id).limit(1))
    except Exception as exc:  # no reachable database
        pytest.skip(f"database not reachable: {exc}")

    try:
        run_ids = await asyncio.gather(_start(), _start(), _start(), _start(), _start())
        assert len(set(run_ids)) == 1, "exactly one row should win the race"

        async with sessionmaker() as session:
            count = await session.scalar(
                select(func.count())
                .select_from(ToolRun)
                .where(
                    ToolRun.tool == "benchmark",
                    ToolRun.payload["submission_id"].astext == submission_id,
                )
            )
        assert count == 1
    finally:
        async with sessionmaker() as session:
            await session.execute(
                ToolRun.__table__.delete().where(
                    ToolRun.payload["submission_id"].astext == submission_id
                )
            )
            await session.commit()


async def test_finish_on_a_brand_new_org_does_not_fk_violate(db_session) -> None:
    """The mirror has not run yet, so `organizations`/`person` have no row
    for these Attio ids. `finish()` seeds both stubs so the FKs hold."""
    repo = ToolRunsRepository(db_session)
    run_id = await repo.start(tool="benchmark", payload={}, idempotency_key=_key())
    org_id = f"org-{uuid4()}"
    person_id = f"person-{uuid4()}"

    await repo.finish(
        run_id,
        "succeeded",
        subjects=SubjectRefs(
            org_attio_id=org_id,
            org_name="Acme Trading LLC",
            person_attio_id=person_id,
            person_name="Dana Founder",
        ),
    )

    row = await _row(db_session, run_id)
    assert row.status == "succeeded"
    assert row.organization_attio_id == org_id
    assert row.person_attio_id == person_id
    assert row.finished_at is not None


async def test_finish_with_a_resolved_org_writes_one_activity_row(db_session) -> None:
    """Step 6: a successful Attio write gets a matching CRM timeline entry,
    joined by `tool_run_id`."""
    repo = ToolRunsRepository(db_session)
    run_id = await repo.start(
        tool="valuation", payload={"submission_id": "abc"}, idempotency_key=_key()
    )
    org_id = f"org-{uuid4()}"

    await repo.finish(
        run_id, "succeeded", subjects=SubjectRefs(org_attio_id=org_id, org_name="Acme Trading LLC")
    )

    row = (
        await db_session.execute(select(Activity).where(Activity.ledger_id == run_id))
    ).scalar_one()
    assert row.subject_type == "Organization"
    assert row.subject_attio_id == org_id
    assert row.source == "lead_magnet"
    assert row.event_type == "lead_magnet.submitted"
    assert (row.ledger_type, row.ledger_id) == ("tool_run", run_id)
    assert row.actor_type == "website_visitor"
    assert row.outcome == "succeeded"
    # The submission stays on the tool run; the activity only links to it.
    assert row.payload == {"kind": "none"}


async def test_finish_without_a_subject_writes_no_activity_row(db_session) -> None:
    """A failed run has no resolved Attio id — `activities` CHECKs that a
    subject is present, so writing here would violate it. Must stay a no-op."""
    repo = ToolRunsRepository(db_session)
    run_id = await repo.start(tool="readiness", payload={}, idempotency_key=_key())

    await repo.finish(run_id, "failed", error="boom")

    rows = (
        (await db_session.execute(select(Activity).where(Activity.ledger_id == run_id)))
        .scalars()
        .all()
    )
    assert rows == []


async def test_finish_succeeds_even_when_the_activity_log_fails(db_session, monkeypatch) -> None:
    """The activity row is best-effort bookkeeping, not the ledger: a database
    error in the activity insert must not stop `finish()` marking the run."""
    repo = ToolRunsRepository(db_session)
    run_id = await repo.start(tool="valuation", payload={}, idempotency_key=_key())
    monkeypatch.setattr(
        recorder_module, "_INSERT", text("INSERT INTO activities(no_such_column) VALUES (1)")
    )

    await repo.finish(  # must not raise
        run_id,
        "succeeded",
        subjects=SubjectRefs(org_attio_id=f"org-{uuid4()}", org_name="Acme"),
    )

    assert (await _row(db_session, run_id)).status == "succeeded"
    rows = (
        (await db_session.execute(select(Activity).where(Activity.ledger_id == run_id)))
        .scalars()
        .all()
    )
    assert rows == []  # the savepoint rolled back only the failed insert


async def test_finish_leaves_role_fk_null_until_the_mirror_lands(db_session) -> None:
    """The role row is resolved by `legacy_entry_id`, which the mirror
    creates. Until then the subquery is over no rows, so the column is NULL
    rather than an error — and `promote_role_fks` fills it in after.

    `payload` is seeded via `set_stage(stage="attio", ...)`, the real path
    `submit.py::_ensure_attio` uses — not a top-level dict — so this test
    exercises the same nested `payload["attio"][key]` shape
    `promote_role_fks` actually reads.
    """
    repo = ToolRunsRepository(db_session)
    run_id = await repo.start(
        tool="valuation",
        payload={},
        idempotency_key=_key(),
    )
    org_id = f"org-{uuid4()}"
    subjects = SubjectRefs(org_attio_id=org_id, org_name="Acme", seller_role_entry_id="entry-xyz")
    await repo.set_stage(run_id, stage="attio", output=asdict(subjects))
    await repo.finish(run_id, "succeeded", subjects=subjects)
    assert (await _row(db_session, run_id)).seller_role_id is None

    # The mirror lands the role row.
    db_session.add(SellerRole(org_attio_id=org_id, legacy_entry_id="entry-xyz"))
    await db_session.flush()

    assert await repo.promote_role_fks() >= 1
    await db_session.refresh(await _row(db_session, run_id))
    row = await _row(db_session, run_id)
    assert row.seller_role_id is not None


async def test_set_stage_merges_rather_than_replaces(db_session) -> None:
    """`payload` also holds the submission and the raw answers — a resume
    that clobbered them would lose the lead it exists to protect."""
    repo = ToolRunsRepository(db_session)
    run_id = await repo.start(
        tool="valuation", payload={"email": "f@acme.com"}, idempotency_key=_key()
    )
    await repo.set_stage(run_id, stage="ai", output={"comps": [{"tk": "AAPL"}]})

    row = await _row(db_session, run_id)
    assert row.payload["email"] == "f@acme.com"
    assert row.payload["stage"] == "ai"
    assert row.payload["ai"] == {"comps": [{"tk": "AAPL"}]}


async def test_claim_stale_only_takes_rows_past_the_cutoff(db_session) -> None:
    repo = ToolRunsRepository(db_session)
    run_id = await repo.start(tool="valuation", payload={}, idempotency_key=_key())
    await repo.set_stage(run_id, stage="attio")

    fresh_cutoff = datetime.now(UTC) - timedelta(hours=1)
    assert [r.id for r in await repo.claim_stale(cutoff=fresh_cutoff)] == []

    claimed = await repo.claim_stale(cutoff=datetime.now(UTC) + timedelta(seconds=1))
    assert run_id in [r.id for r in claimed]
    assert (await _row(db_session, run_id)).attempt_count == 2


async def test_claim_stale_cutoff_actually_advances(db_session) -> None:
    """Gating on `started_at` alone would mean the cutoff never moves and
    every sweep re-fires the same row instantly. `last_attempt_at` is what
    makes the second claim in the same instant impossible."""
    repo = ToolRunsRepository(db_session)
    run_id = await repo.start(tool="valuation", payload={}, idempotency_key=_key())
    await repo.set_stage(run_id, stage="attio")

    cutoff = datetime.now(UTC) + timedelta(seconds=1)
    assert run_id in [r.id for r in await repo.claim_stale(cutoff=cutoff)]
    # Same cutoff, immediately again: last_attempt_at is now ~now, so the
    # row must not come back until the next window.
    assert run_id not in [
        r.id for r in await repo.claim_stale(cutoff=datetime.now(UTC) - timedelta(seconds=1))
    ]


async def test_readiness_ai_failure_is_never_retried(db_session) -> None:
    """Readiness has no deterministic fallback by decision, so a resume
    would have to re-call Bedrock. Its ceiling is 1 — the original attempt
    and nothing more. The write-ahead row keeps the lead; the report is
    lost either way.

    Note the setup: an AI failure leaves **no** stage recorded, because
    `stage` marks what *completed*. Setting `stage="ai"` here would describe
    a run whose AI succeeded and whose Attio write failed — the opposite
    case, and free to retry. Getting that backwards let a real readiness
    failure be resumed and re-billed; the end-to-end simulation caught it.
    """
    repo = ToolRunsRepository(db_session)
    run_id = await repo.start(tool="readiness", payload={}, idempotency_key=_key())

    claimed = await repo.claim_stale(cutoff=datetime.now(UTC) + timedelta(seconds=1))
    assert run_id not in [r.id for r in claimed]

    abandoned = await repo.abandon_past_ceiling(cutoff=datetime.now(UTC) + timedelta(seconds=1))
    assert run_id in [r.id for r in abandoned]
    assert (await _row(db_session, run_id)).status == "abandoned"


@pytest.mark.parametrize(
    "tool,stage_completed,claims",
    [
        # 'ai' completed => the Attio write failed. The model output is
        # stored and already paid for, so retrying is free and idempotent.
        ("valuation", "ai", True),
        ("readiness", "ai", True),
        ("benchmark", "ai", True),
        # 'attio' completed => only `finish` failed. Equally free.
        ("valuation", "attio", True),
        ("readiness", "attio", True),
        # Nothing completed => the AI call itself failed. Valuation and
        # benchmark resume once, from their deterministic fallback...
        ("valuation", None, True),
        ("benchmark", None, True),
        # ...and readiness never does, because it has no fallback and a
        # resume would re-bill Bedrock for a report already shown as an error.
        ("readiness", None, False),
    ],
)
async def test_ceilings_per_failure_class(db_session, tool, stage_completed, claims) -> None:
    """`stage` is the last step that COMPLETED, not where the run failed."""
    repo = ToolRunsRepository(db_session)
    run_id = await repo.start(tool=tool, payload={}, idempotency_key=_key())
    if stage_completed is not None:
        await repo.set_stage(run_id, stage=stage_completed)
    claimed = [
        r.id for r in await repo.claim_stale(cutoff=datetime.now(UTC) + timedelta(seconds=1))
    ]
    assert (run_id in claimed) is claims


async def test_a_repeated_finish_with_the_same_outcome_writes_one_activity(db_session) -> None:
    repo = ToolRunsRepository(db_session)
    run_id = await repo.start(tool="valuation", payload={}, idempotency_key=_key())
    subjects = SubjectRefs(org_attio_id=f"org-{uuid4()}", org_name="Acme")

    await repo.finish(run_id, "succeeded", subjects=subjects)
    await repo.finish(run_id, "succeeded", subjects=subjects)

    rows = (
        (await db_session.execute(select(Activity).where(Activity.ledger_id == run_id)))
        .scalars()
        .all()
    )
    assert len(rows) == 1


async def test_a_failed_then_succeeded_run_records_both_outcomes(db_session) -> None:
    repo = ToolRunsRepository(db_session)
    run_id = await repo.start(tool="valuation", payload={}, idempotency_key=_key())
    subjects = SubjectRefs(org_attio_id=f"org-{uuid4()}", org_name="Acme")

    await repo.finish(run_id, "failed", subjects=subjects, error="attio down")
    await repo.finish(run_id, "succeeded", subjects=subjects)

    outcomes = (
        (await db_session.execute(select(Activity.outcome).where(Activity.ledger_id == run_id)))
        .scalars()
        .all()
    )
    assert sorted(outcomes) == ["failed", "succeeded"]


def _later() -> datetime:
    return datetime.now(UTC) + timedelta(seconds=1)


async def test_a_report_sync_job_is_claimed_while_pending_and_never_once_done(db_session) -> None:
    jobs = ReportSyncJobsRepository(db_session)
    job = await jobs.add(slug="padel-in-the-gulf", previous_slug="padel-old")
    row = await _row(db_session, job.id)
    assert (row.tool, row.status, row.attempt_count) == ("report_sync", "running", 1)

    assert await jobs.claim_stale(cutoff=datetime.now(UTC) - timedelta(hours=1)) == []
    (claimed,) = [j for j in await jobs.claim_stale(cutoff=_later()) if j.id == job.id]
    assert (claimed.slug, claimed.previous_slug, claimed.attempt_count) == (
        "padel-in-the-gulf",
        "padel-old",
        2,
    )

    await jobs.finish(job.id)
    assert (await _row(db_session, job.id)).status == "succeeded"
    assert job.id not in [j.id for j in await jobs.claim_stale(cutoff=_later())]


async def test_a_report_sync_job_past_its_cap_is_abandoned(db_session) -> None:
    jobs = ReportSyncJobsRepository(db_session)
    job = await jobs.add(slug="never-renders", previous_slug=None)
    for _ in range(2):
        assert job.id in [j.id for j in await jobs.claim_stale(cutoff=_later())]

    assert job.id not in [j.id for j in await jobs.claim_stale(cutoff=_later())]
    assert job.id in [j.id for j in await jobs.abandon_past_ceiling(cutoff=_later())]
    assert (await _row(db_session, job.id)).status == "abandoned"


async def test_the_lead_sweeper_never_touches_a_report_sync_job(db_session) -> None:
    """The lead pipeline has no `report_sync` tool, and would fail every pass on one."""
    jobs = ReportSyncJobsRepository(db_session)
    job = await jobs.add(slug="padel-in-the-gulf", previous_slug=None)
    for _ in range(2):
        await jobs.claim_stale(cutoff=_later())

    leads = ToolRunsRepository(db_session)
    assert job.id not in [r.id for r in await leads.claim_stale(cutoff=_later())]
    assert job.id not in [r.id for r in await leads.abandon_past_ceiling(cutoff=_later())]
    assert (await _row(db_session, job.id)).status == "running"
