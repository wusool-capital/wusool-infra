"""One sweep pass. The ceilings themselves are enforced in SQL and covered
in `tests/integration/test_tool_runs_repository.py`; this covers what the
pass does with what the repository hands back.

Report jobs use an in-memory store honouring the cutoff, cap and done status, as the SQL does.
"""

import logging
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.modules.lead_magnets.application.shared.sweeper import sweep_once
from app.modules.lead_magnets.domain.insights_report.sync_job import ReportSyncJob
from app.modules.lead_magnets.domain.shared.tool_run import Tool, ToolRunRecord


def _record(tool: Tool = "valuation", stage: str | None = "attio") -> ToolRunRecord:
    return ToolRunRecord(
        id=uuid4(), tool=tool, status="failed", attempt_count=2, payload={}, stage=stage
    )


class _FakePort:
    def __init__(self, *, claimed=(), abandoned=(), promoted=0) -> None:
        self._claimed = list(claimed)
        self._abandoned = list(abandoned)
        self._promoted = promoted
        self.cutoffs: list[datetime] = []
        self.promote_calls = 0

    async def promote_role_fks(self) -> int:
        self.promote_calls += 1
        return self._promoted

    async def abandon_past_ceiling(self, *, cutoff):
        self.cutoffs.append(cutoff)
        return self._abandoned

    async def claim_stale(self, *, cutoff):
        self.cutoffs.append(cutoff)
        return self._claimed


class _FakeSubmissions:
    def __init__(self) -> None:
        self.completed: list[UUID] = []

    async def complete(self, run) -> None:
        self.completed.append(run.id)


@dataclass
class _Row:
    job: ReportSyncJob
    last_attempt: datetime
    status: str = "running"


class _FakeReportJobs:
    def __init__(self, *, ceiling: int = 3) -> None:
        self._ceiling = ceiling
        self.rows: dict[UUID, _Row] = {}

    def saved(self, slug: str, *, age_s: int, attempts: int = 1, status: str = "running") -> UUID:
        job = ReportSyncJob(id=uuid4(), slug=slug, previous_slug=None, attempt_count=attempts)
        last_attempt = datetime.now(UTC) - timedelta(seconds=age_s)
        self.rows[job.id] = _Row(job, last_attempt, status)
        return job.id

    def status(self, job_id: UUID) -> str:
        return self.rows[job_id].status

    async def finish(self, job_id: UUID) -> None:
        self.rows[job_id].status = "succeeded"

    async def claim_stale(self, *, cutoff: datetime) -> list[ReportSyncJob]:
        claimed = []
        for row in self._pending(cutoff):
            if row.job.attempt_count < self._ceiling:
                row.job = replace(row.job, attempt_count=row.job.attempt_count + 1)
                row.last_attempt = datetime.now(UTC)
                claimed.append(row.job)
        return claimed

    async def abandon_past_ceiling(self, *, cutoff: datetime) -> list[ReportSyncJob]:
        abandoned = []
        for row in self._pending(cutoff):
            if row.job.attempt_count >= self._ceiling:
                row.status = "abandoned"
                abandoned.append(row.job)
        return abandoned

    def _pending(self, cutoff: datetime) -> list[_Row]:
        return [r for r in self.rows.values() if r.status == "running" and r.last_attempt < cutoff]


class _FakeReportSync:
    def __init__(self, *, failing: frozenset[str] = frozenset()) -> None:
        self._failing = failing
        self.synced: list[str | None] = []

    async def sync(self, *, slug: str | None, previous_slug: str | None) -> bool:
        self.synced.append(slug)
        if slug in self._failing:
            raise RuntimeError("chromium crashed")
        return True


async def _sweep(
    port: _FakePort,
    submissions: _FakeSubmissions,
    *,
    reports: _FakeReportJobs | None = None,
    sync: _FakeReportSync | None = None,
    stale_after_s: int = 300,
) -> int:
    return await sweep_once(
        port,
        submissions,
        reports or _FakeReportJobs(),
        sync or _FakeReportSync(),
        stale_after_s=stale_after_s,
    )


async def test_sweep_resumes_every_claimed_run() -> None:
    runs = [_record(), _record("benchmark")]
    port, submissions = _FakePort(claimed=runs), _FakeSubmissions()

    assert await _sweep(port, submissions) == 2
    assert submissions.completed == [r.id for r in runs]


async def test_sweep_promotes_role_fks_every_pass() -> None:
    """The mirror lands role rows after `finish` ran, so the FK back-fill has
    to be part of the routine pass, not a one-off."""
    port, submissions = _FakePort(promoted=3), _FakeSubmissions()
    await _sweep(port, submissions)
    assert port.promote_calls == 1


async def test_abandoned_runs_are_not_resumed() -> None:
    """Past its ceiling means a human is needed — resuming it would just
    burn another attempt."""
    port, submissions = _FakePort(abandoned=[_record("readiness", "ai")]), _FakeSubmissions()
    assert await _sweep(port, submissions) == 0
    assert submissions.completed == []


async def test_cutoff_is_in_the_past_by_the_stale_window() -> None:
    port, submissions = _FakePort(), _FakeSubmissions()
    before = datetime.now(UTC)
    await _sweep(port, submissions, stale_after_s=600)
    assert port.cutoffs, "the pass must ask the repository for stale rows"
    assert all((before - c).total_seconds() >= 599 for c in port.cutoffs)


async def test_a_lost_render_older_than_the_cutoff_is_synced_and_a_done_one_skipped() -> None:
    """The 30 Nov case: the webhook saved the job, then a deploy killed its render."""
    reports, sync = _FakeReportJobs(), _FakeReportSync()
    lost = reports.saved("padel-in-the-gulf", age_s=600)
    done = reports.saved("rendered-already", age_s=600, status="succeeded")
    fresh = reports.saved("rendering-now", age_s=10)

    resumed = await _sweep(_FakePort(), _FakeSubmissions(), reports=reports, sync=sync)

    assert sync.synced == ["padel-in-the-gulf"]
    assert resumed == 1
    assert reports.status(lost) == "succeeded"
    assert reports.status(done) == "succeeded"
    assert reports.status(fresh) == "running", "its own webhook render may still be running"


async def test_a_failed_render_is_logged_with_its_slug_and_left_for_the_next_pass(
    caplog: pytest.LogCaptureFixture,
) -> None:
    reports = _FakeReportJobs()
    job = reports.saved("broken-report", age_s=600)
    lead = _record()
    submissions = _FakeSubmissions()

    await _sweep(
        _FakePort(claimed=[lead]),
        submissions,
        reports=reports,
        sync=_FakeReportSync(failing=frozenset({"broken-report"})),
    )

    assert "insights_report_sync_failed slug=broken-report" in caplog.text
    assert reports.status(job) == "running"
    assert reports.rows[job].job.attempt_count == 2
    assert submissions.completed == [lead.id], "a failed render must not stop the lead resumes"


async def test_a_render_past_its_cap_is_abandoned_for_a_human(
    caplog: pytest.LogCaptureFixture,
) -> None:
    reports, sync = _FakeReportJobs(ceiling=3), _FakeReportSync()
    job = reports.saved("never-renders", age_s=600, attempts=3)

    with caplog.at_level(logging.ERROR):
        assert await _sweep(_FakePort(), _FakeSubmissions(), reports=reports, sync=sync) == 0

    assert sync.synced == []
    assert reports.status(job) == "abandoned"
    assert "insights_report_sync_abandoned slug=never-renders" in caplog.text


async def test_a_report_job_query_error_does_not_skip_the_lead_resumes(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class _Down(_FakeReportJobs):
        async def abandon_past_ceiling(self, *, cutoff: datetime) -> list[ReportSyncJob]:
            raise ConnectionError("database restarting")

    lead, submissions = _record(), _FakeSubmissions()

    assert await _sweep(_FakePort(claimed=[lead]), submissions, reports=_Down()) == 1

    assert submissions.completed == [lead.id]
    assert "insights_report_sync_sweep_failed" in caplog.text
