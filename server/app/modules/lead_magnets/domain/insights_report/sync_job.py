"""A saved Sanity publish, kept in `tool_runs` so the sweeper can redo a render a restart lost."""

from dataclasses import dataclass
from typing import Final, Literal
from uuid import UUID

REPORT_SYNC: Final[Literal["report_sync"]] = "report_sync"


@dataclass(frozen=True)
class ReportSyncJob:
    id: UUID
    slug: str | None
    previous_slug: str | None
    attempt_count: int
