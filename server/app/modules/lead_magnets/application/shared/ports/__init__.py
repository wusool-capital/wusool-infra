"""Every seam `application/` depends on: the LLM, the web search, the Attio
write, the ledger, the report reads, the renderer, pending report
renders and unlocks, and report analytics — one Protocol per file,
re-exported here as this package's public surface so existing
`from .ports import X` call sites are unaffected by the split.
"""

from app.modules.lead_magnets.application.shared.ports.analytics import AnalyticsPort
from app.modules.lead_magnets.application.shared.ports.attio import AttioWriterPort
from app.modules.lead_magnets.application.shared.ports.llm import LeadLLMPort
from app.modules.lead_magnets.application.shared.ports.page_fetcher import PageFetcherPort
from app.modules.lead_magnets.application.shared.ports.peer_dataset import PeerDatasetPort
from app.modules.lead_magnets.application.shared.ports.report_renderer import ReportRendererPort
from app.modules.lead_magnets.application.shared.ports.report_source import ReportSourcePort
from app.modules.lead_magnets.application.shared.ports.report_sync_jobs import (
    ReportSyncJobsPort,
)
from app.modules.lead_magnets.application.shared.ports.search import SearchPort
from app.modules.lead_magnets.application.shared.ports.tool_runs import ToolRunsPort
from app.modules.lead_magnets.application.shared.ports.unlock_challenges import (
    UnlockChallengesPort,
)

__all__ = [
    "AnalyticsPort",
    "AttioWriterPort",
    "LeadLLMPort",
    "PageFetcherPort",
    "PeerDatasetPort",
    "ReportRendererPort",
    "ReportSourcePort",
    "ReportSyncJobsPort",
    "SearchPort",
    "ToolRunsPort",
    "UnlockChallengesPort",
]
