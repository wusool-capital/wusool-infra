"""Pending Sanity renders, as `tool_runs` rows with `tool = 'report_sync'`.

`running` means not yet rendered, whether its attempt is in flight, failed or
was lost to a restart. The lead claims in `tool_runs_repository.py` skip these
rows; only the queries here touch them.

Transaction boundaries belong to the caller: `execute` only, never `commit`.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, func, insert, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tool_run import ToolRun
from app.modules.lead_magnets.domain.insights_report.sync_job import REPORT_SYNC, ReportSyncJob
from app.modules.lead_magnets.persistence.mappers import ReportSyncPayload, to_report_sync_job

# The webhook's own attempt plus two sweeper retries. Past this, a human looks.
_CEILING = 3

_PENDING = and_(ToolRun.tool == REPORT_SYNC, ToolRun.status == "running")

# Gating on `started_at` alone would re-claim the same job on every pass.
_LAST_ATTEMPT = func.coalesce(
    func.cast(ToolRun.payload["last_attempt_at"].astext, ToolRun.started_at.type),
    ToolRun.started_at,
)


class ReportSyncJobsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, *, slug: str | None, previous_slug: str | None) -> ReportSyncJob:
        payload = ReportSyncPayload(slug=slug, previous_slug=previous_slug)
        job_id = (
            await self._session.execute(
                insert(ToolRun)
                .values(tool=REPORT_SYNC, status="running", payload=payload.model_dump())
                .returning(ToolRun.id)
            )
        ).scalar_one()
        return ReportSyncJob(id=job_id, slug=slug, previous_slug=previous_slug, attempt_count=1)

    async def finish(self, job_id: UUID) -> None:
        await self._session.execute(
            update(ToolRun)
            .where(ToolRun.id == job_id)
            .values(status="succeeded", finished_at=func.now())
        )

    async def claim_stale(self, *, cutoff: datetime) -> list[ReportSyncJob]:
        """The conditional `UPDATE ... RETURNING` is the lock, as in `ToolRunsRepository`."""
        stmt = (
            update(ToolRun)
            .where(_PENDING, ToolRun.attempt_count < _CEILING, _LAST_ATTEMPT < cutoff)
            .values(
                attempt_count=ToolRun.attempt_count + 1,
                payload=ToolRun.payload.op("||")(
                    func.jsonb_build_object("last_attempt_at", func.now())
                ),
            )
            .returning(ToolRun)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [to_report_sync_job(row) for row in rows]

    async def abandon_past_ceiling(self, *, cutoff: datetime) -> list[ReportSyncJob]:
        """Waits out the last attempt's own window before giving up on it."""
        stmt = (
            update(ToolRun)
            .where(_PENDING, ToolRun.attempt_count >= _CEILING, _LAST_ATTEMPT < cutoff)
            .values(status="abandoned", finished_at=func.now())
            .returning(ToolRun)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [to_report_sync_job(row) for row in rows]
