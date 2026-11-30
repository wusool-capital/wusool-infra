"""Retries whatever the write contract left unfinished, and any report
render that a restart or failure left pending.

The sweeper never spends money. `SubmissionService.complete` reuses any
stored AI output and, where a run's AI stage failed, resumes from the
deterministic fallback rather than calling Bedrock again. The per-class
retry ceilings live in the repository as one SQL CASE, so a row is never
even claimed past its own limit.

The timer and the session that drive this live in `bootstrap.py` — this
layer may not import `persistence/`, and keeping the loop out of here also
makes one pass directly testable.
"""

import logging
from datetime import UTC, datetime, timedelta

from app.modules.lead_magnets.application.insights_report.sync import ReportSync, run_sync_job
from app.modules.lead_magnets.application.shared.ports import ReportSyncJobsPort, ToolRunsPort
from app.modules.lead_magnets.application.shared.service import LeadMagnetService

logger = logging.getLogger(__name__)


async def sweep_once(
    tool_runs: ToolRunsPort,
    submissions: LeadMagnetService,
    report_jobs: ReportSyncJobsPort,
    report_sync: ReportSync,
    *,
    stale_after_s: int,
) -> int:
    """One pass. Returns how many runs and report renders were resumed."""
    cutoff = datetime.now(UTC) - timedelta(seconds=stale_after_s)
    try:
        renders = await _resume_report_syncs(report_jobs, report_sync, cutoff)
    except Exception:  # noqa: BLE001 - a report-job error must not skip the lead resumes
        logger.exception("insights_report_sync_sweep_failed")
        renders = 0

    promoted = await tool_runs.promote_role_fks()
    if promoted:
        logger.info("lead_magnet_sweeper_promoted_role_fks count=%d", promoted)

    for run in await tool_runs.abandon_past_ceiling(cutoff=cutoff):
        # Past its ceiling and still unfinished: this one needs a human.
        logger.error(
            "lead_magnet_run_abandoned run_id=%s tool=%s attempts=%d stage=%s",
            run.id,
            run.tool,
            run.attempt_count,
            run.stage,
        )

    claimed = await tool_runs.claim_stale(cutoff=cutoff)
    for run in claimed:
        logger.info(
            "lead_magnet_sweeper_resuming run_id=%s tool=%s attempt=%d stage=%s",
            run.id,
            run.tool,
            run.attempt_count,
            run.stage,
        )
        await submissions.complete(run)
    return renders + len(claimed)


async def _resume_report_syncs(jobs: ReportSyncJobsPort, sync: ReportSync, cutoff: datetime) -> int:
    """Runs before the lead work, so the pass opens no transaction that a render would hold."""
    for job in await jobs.abandon_past_ceiling(cutoff=cutoff):
        logger.error(
            "insights_report_sync_abandoned slug=%s previous_slug=%s attempts=%d",
            job.slug,
            job.previous_slug,
            job.attempt_count,
        )

    claimed = await jobs.claim_stale(cutoff=cutoff)
    for job in claimed:
        logger.info("insights_report_sync_resuming slug=%s attempt=%d", job.slug, job.attempt_count)
        await run_sync_job(sync, jobs, job)
    return len(claimed)
