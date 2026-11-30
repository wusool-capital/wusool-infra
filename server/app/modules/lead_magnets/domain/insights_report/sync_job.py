"""One Sanity publish waiting to be rendered.

Saved before the webhook answers, so a render lost to a restart is still on
disk for the sweeper. Kept in `tool_runs` under its own tool name.
"""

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
