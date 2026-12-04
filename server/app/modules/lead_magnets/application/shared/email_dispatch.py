"""Routes a tool name to its own email content builders — the email
counterpart to `pipelines.py`'s `Pipelines.run` dispatch.
"""

from app.modules.lead_magnets.domain.benchmark import email as benchmark_email
from app.modules.lead_magnets.domain.buyer_network import email as buyer_network_email
from app.modules.lead_magnets.domain.get_started import email as get_started_email
from app.modules.lead_magnets.domain.readiness import email as readiness_email
from app.modules.lead_magnets.domain.refer import email as refer_email
from app.modules.lead_magnets.domain.shared.book_call import book_call_href
from app.modules.lead_magnets.domain.shared.email_content import EmailContent
from app.modules.lead_magnets.domain.shared.lead_event import is_lead_tool
from app.modules.lead_magnets.domain.shared.tool_run import SubjectRefs
from app.modules.lead_magnets.domain.valuation import email as valuation_email
from app.modules.utilities.domain.json_types import JsonObject

_BUILDERS = {
    "valuation": valuation_email,
    "readiness": readiness_email,
    "benchmark": benchmark_email,
    "buyer_network": buyer_network_email,
    "get_started": get_started_email,
    "refer": refer_email,
}


def sends_emails(tool: str) -> bool:
    """Report unlocks send none: PRD 3 asks for the CRM records only."""
    return tool in _BUILDERS


def build_confirmation_email(
    tool: str, payload: JsonObject, public_base_url: str = ""
) -> EmailContent:
    if not is_lead_tool(tool):
        raise KeyError(tool)
    submission_id = str(payload.get("submission_id") or "")
    href = book_call_href(public_base_url, tool, submission_id)
    return _BUILDERS[tool].build_confirmation(payload, href)


def build_internal_email(
    tool: str, payload: JsonObject, ai: JsonObject, subjects: SubjectRefs
) -> EmailContent:
    return _BUILDERS[tool].build_internal(payload, ai, subjects)
