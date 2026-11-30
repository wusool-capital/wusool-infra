"""`tool_runs` row → domain record.

Its own file rather than inlined in the repository, matching `meetings` and
`matching_engine`: this is where the ORM type stops. `application/` only ever
sees `ToolRunRecord`, so a column rename cannot reach a use case.
"""

from pydantic import BaseModel, ConfigDict

from app.models.tool_run import ToolRun
from app.modules.lead_magnets.domain.insights_report.sync_job import ReportSyncJob
from app.modules.lead_magnets.domain.shared.tool_run import ToolRunRecord, parse_tool


class ReportSyncPayload(BaseModel):
    """A `report_sync` row's `payload`. The sweeper also stamps `last_attempt_at` there."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    slug: str | None
    previous_slug: str | None


def to_tool_run_record(row: ToolRun) -> ToolRunRecord:
    payload = row.payload or {}
    return ToolRunRecord(
        id=row.id,
        # `tool_runs.tool` is plain text with no CHECK behind it, unlike
        # `status` — validated here so `Tool` stays honest.
        tool=parse_tool(row.tool),
        status=row.status,
        attempt_count=row.attempt_count,
        payload=payload,
        stage=payload.get("stage"),
    )


def to_report_sync_job(row: ToolRun) -> ReportSyncJob:
    payload = ReportSyncPayload.model_validate(row.payload)
    return ReportSyncJob(
        id=row.id,
        slug=payload.slug,
        previous_slug=payload.previous_slug,
        attempt_count=row.attempt_count,
    )
