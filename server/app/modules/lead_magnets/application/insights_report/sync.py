"""Prepares a report published in Sanity for readers: its flattened page and its PDF.

Triggered by Sanity's publish webhook, and retried by the sweeper when a saved
job never finished. Every call re-reads the report rather than trusting the
webhook body, so a retried or out-of-order delivery still lands the current state.

It also flattens the pasted HTML once per version: some exports draw their
pages with JavaScript, and a gate can only split what is already on the page.
"""

import logging

from app.modules.lead_magnets.application.shared.ports import (
    ReportRendererPort,
    ReportSourcePort,
    ReportSyncJobsPort,
)
from app.modules.lead_magnets.domain.insights_report.images import (
    data_images,
    swap_images,
    web_images,
)
from app.modules.lead_magnets.domain.insights_report.report import fingerprint
from app.modules.lead_magnets.domain.insights_report.split import split_report
from app.modules.lead_magnets.domain.insights_report.sync_job import ReportSyncJob

logger = logging.getLogger(__name__)


class ReportSync:
    def __init__(self, *, source: ReportSourcePort, renderer: ReportRendererPort) -> None:
        self._source = source
        self._renderer = renderer

    async def sync(self, *, slug: str | None, previous_slug: str | None) -> bool:
        """`slug` is `None` when the report was deleted or unpublished;
        `previous_slug` differs from it when an editor renamed the slug. Either way the
        old slug is refreshed, so the cache stops serving a report that is gone. The
        banner pin is the website's job: its own Sanity Function unticks the others.
        `False` while the PDF is missing, so the saved job stays pending for a reprint."""
        if previous_slug and previous_slug != slug:
            await self._source.refresh(previous_slug)
        if slug is None:
            return True

        printed = True
        source = await self._source.source(slug)
        if source is not None:
            version = fingerprint(source.html, source.free_pages)
            if source.rendered_from != version:
                rendered = await self._renderer.render(source.html, free_pages=source.free_pages)
                rendered = await self._externalize_images(rendered)
                # The PDF prints from the full-size pictures; readers get the web-sized ones.
                web = web_images(rendered)
                preview, _ = split_report(web)
                pdf_url = await self._print(slug, rendered)
                printed = bool(pdf_url)
                saved = await self._source.save_rendered(
                    source,
                    html=web,
                    preview_end=len(preview),
                    rendered_from=version,
                    pdf_url=pdf_url,
                )
            elif not source.rendered_pdf and (current := await self._source.refresh(slug)):
                # Flattened before PDFs existed, or the last print failed: print it now.
                pdf_url = await self._print(slug, current.html)
                printed = bool(pdf_url)
                saved = not pdf_url or await self._source.save_pdf(source, pdf_url)
            else:
                saved = True
            if not saved:
                # Edited again mid-render; that edit's own webhook syncs the newer version.
                logger.info("insights_report_sync_superseded slug=%s", slug)
                return True

        await self._source.refresh(slug)
        return printed

    async def _print(self, slug: str, html: str) -> str:
        """The PDF's CDN URL, or empty when printing failed. A failed print must not keep a
        finished report off the site: a later sync of the same version prints it again."""
        try:
            pdf = await self._renderer.pdf(html)
            return await self._source.upload_image(pdf, "application/pdf")
        except Exception:  # noqa: BLE001 - Chromium, the upload and the timeout all fail differently
            logger.exception("insights_report_pdf_failed slug=%s", slug)
            return ""

    async def _externalize_images(self, html: str) -> str:
        """Embedded pictures break Sanity's 4 MB save limit. Runs before the split."""
        urls = {
            image.uri: await self._source.upload_image(image.data, image.mime)
            for image in data_images(html)
        }
        return swap_images(html, urls)


async def run_sync_job(sync: ReportSync, jobs: ReportSyncJobsPort, job: ReportSyncJob) -> None:
    """Never raises. A failed or unprinted sync stays pending for the sweeper;
    a superseded one is done."""
    try:
        if await sync.sync(slug=job.slug, previous_slug=job.previous_slug):
            await jobs.finish(job.id)
    except Exception:  # noqa: BLE001 - Sanity, Chromium and the database all fail differently
        logger.exception(
            "insights_report_sync_failed slug=%s previous_slug=%s attempt=%d",
            job.slug,
            job.previous_slug,
            job.attempt_count,
        )
