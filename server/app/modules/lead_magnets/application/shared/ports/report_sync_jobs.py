"""The pending-render seam. Faked in tests; `bootstrap._ReportSyncJobs`
implements it, committing each call."""

from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.lead_magnets.domain.insights_report.sync_job import ReportSyncJob


class ReportSyncJobsPort(Protocol):
    async def add(self, *, slug: str | None, previous_slug: str | None) -> ReportSyncJob:
        """Records a publish as pending, before anything renders."""
        ...

    async def finish(self, job_id: UUID) -> None:
        """Marks the job done; the sweeper never claims it again."""
        ...

    async def claim_stale(self, *, cutoff: datetime) -> list[ReportSyncJob]:
        """Pending jobs last tried before `cutoff`, under the cap, with the attempt
        counted. Never claimed twice."""
        ...

    async def abandon_past_ceiling(self, *, cutoff: datetime) -> list[ReportSyncJob]:
        """Pending jobs whose last allowed attempt is older than `cutoff`,
        now marked abandoned."""
        ...
