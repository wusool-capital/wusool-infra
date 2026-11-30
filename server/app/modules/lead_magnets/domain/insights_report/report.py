"""A gated report as the rest of the module sees it. Pure — no vendor types.

`providers/sanity` builds a `ReportDocument` from the CMS response; nothing
else knows the vendor's field names.
"""

import hashlib
from dataclasses import dataclass

from app.modules.lead_magnets.domain.benchmark.benchmark_routing import FREE_MAIL


@dataclass(frozen=True)
class ReportDocument:
    slug: str
    title: str
    html: str
    document_id: str
    # Where the free preview ends in `html`; set at publish, so readers never re-split.
    preview_end: int = 0
    # CDN file of the live bundle; only an unlocked reader of an interactive report is given it.
    interactive_url: str | None = None
    # Printed once per version at publish; `None` until then, so downloads never run Chromium.
    pdf_url: str | None = None


@dataclass(frozen=True)
class ReportSource:
    """The HTML as the editor pasted it, and which version was last flattened."""

    document_id: str
    revision: str
    html: str
    rendered_from: str | None
    # CDN URL of the printed PDF; empty or `None` when the last print failed or never ran.
    rendered_pdf: str | None = None
    # Pasted HTML only: pages shown before the gate. A rich report carries its own gate.
    free_pages: int = 1


# Bump when the renderer's output changes, so published reports are flattened again.
# 7: the Wusool Website project's reports still point at pictures in the old project.
RENDER_VERSION = "7"


def fingerprint(html: str, free_pages: int = 1) -> str:
    """Identifies one version of a report's source HTML and gate, so it is flattened once."""
    return hashlib.sha256(f"{RENDER_VERSION}\n{free_pages}\n{html}".encode()).hexdigest()


def org_domain(email: str) -> str | None:
    """Free-mail domains are left out: every Gmail reader would otherwise
    dedup onto one shared "gmail.com" organisation."""
    domain = email.rpartition("@")[2].strip().lower()
    if not domain or domain in FREE_MAIL:
        return None
    return domain
