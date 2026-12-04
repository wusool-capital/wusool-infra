"""Referral-partner confirmation and internal-notice email content."""

from app.modules.lead_magnets.domain.shared.book_call import calendar_url
from app.modules.lead_magnets.domain.shared.email_content import (
    EmailContent,
    ReplyDraft,
    format_consent,
    render_confirmation_shell,
    render_field_rows,
    render_internal_shell,
)
from app.modules.lead_magnets.domain.shared.schemas import ReferPayload
from app.modules.lead_magnets.domain.shared.tool_run import SubjectRefs
from app.modules.utilities.domain.json_types import JsonObject

_CONFIRMATION_SUBJECT = "Thanks for your interest in referring to Wusool Capital"
_REPLY = ReplyDraft(
    confirmation_subject=_CONFIRMATION_SUBJECT,
    thank_you="Thank you for getting in touch about referring to Wusool Capital.",
    purpose="talk through how a referral partnership would work",
    booking_url=calendar_url("refer"),
)
_TYPE_LABELS = {"register": "Register as a partner", "introduce": "Introduce a business"}


def build_confirmation(payload: JsonObject, cta_href: str) -> EmailContent:
    if ReferPayload.model_validate(payload).type == "introduce":
        sub = "A member of our team will contact you about the business you introduced."
        body = (
            "Thank you for introducing a business to Wusool Capital. We'll reach out to "
            "you first, and only approach the owner once we have spoken."
        )
    else:
        sub = "A member of our team will be in touch about your partnership."
        body = (
            "Thank you for registering your interest in becoming a Wusool Capital referral "
            "partner. We'll review your details and reach out to discuss next steps."
        )
    return EmailContent(
        subject=_CONFIRMATION_SUBJECT,
        html=render_confirmation_shell(
            tag="Referral Partner",
            heading="We've got it.",
            sub=sub,
            body=body,
            cta_text="Book a Call",
            cta_href=cta_href,
        ),
    )


def build_internal(payload: JsonObject, ai: JsonObject, subjects: SubjectRefs) -> EmailContent:
    referral = ReferPayload.model_validate(payload)
    kind = _TYPE_LABELS.get(referral.type, referral.type or "-")
    firm = referral.firm or "Unknown"

    fields = [
        ("Type", kind),
        ("Firm", firm),
        ("Mobile", referral.phone or "-"),
    ]
    if referral.type == "introduce":
        fields.append(("Owner has agreed", format_consent(referral.owner_consent)))
    fields += [("Notes", referral.notes or "-"), ("Page source", referral.source or "-")]
    rows = render_field_rows(fields)

    return EmailContent(
        # Collapsing whitespace strips CR/LF so the firm cannot inject a header.
        subject=f"New Referral - {' '.join(firm.split())} ({kind})",
        html=render_internal_shell(
            badge="New Referral",
            badge_color="#3e6fc9",
            title=firm,
            lead_name=referral.name,
            reply=_REPLY,
            lead_email=referral.email,
            rows_html=rows,
            org_url=None,
            deal_url=None,
        ),
    )
