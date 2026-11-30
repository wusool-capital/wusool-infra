"""`ReportSync`: what a Sanity publish does to the flattened report and its PDF."""

from dataclasses import replace
from uuid import UUID, uuid4

import pytest

from app.modules.lead_magnets.application.insights_report.sync import ReportSync, run_sync_job
from app.modules.lead_magnets.domain.insights_report.report import (
    ReportDocument,
    ReportSource,
    fingerprint,
)
from app.modules.lead_magnets.domain.insights_report.split import split_report
from app.modules.lead_magnets.domain.insights_report.sync_job import ReportSyncJob


def _report(slug: str = "buyouts-in-the-gcc") -> ReportDocument:
    return ReportDocument(document_id="doc-1", slug=slug, title="Buyouts", html="<p>x</p>")


class _FakeSource:
    """Every report already flattened and printed from its current HTML, unless `stale`
    (neither) or `unprinted` (flattened only)."""

    def __init__(
        self,
        *reports: ReportDocument,
        stale: bool = False,
        unprinted: bool = False,
        free_pages: int = 1,
    ) -> None:
        self._reports = {r.slug: r for r in reports}
        self._stale = stale
        self._unprinted = unprinted
        self.free_pages = free_pages
        self.superseded = False
        self.saved: list[tuple[str, str, int, str]] = []
        self.pdfs: list[str] = []
        self.uploaded: list[tuple[bytes, str]] = []
        self.refreshed: list[str] = []

    async def get(self, slug: str) -> ReportDocument | None:
        raise AssertionError("the sync must read fresh, never the cached copy")

    async def refresh(self, slug: str) -> ReportDocument | None:
        self.refreshed.append(slug)
        return self._reports.get(slug)

    async def source(self, slug: str) -> ReportSource | None:
        report = self._reports.get(slug)
        if report is None:
            return None
        rendered_from = None if self._stale else fingerprint(report.html)
        return ReportSource(
            document_id=f"id-{slug}",
            revision="rev-1",
            html=report.html,
            rendered_from=rendered_from,
            rendered_pdf=None
            if self._stale or self._unprinted
            else "https://cdn.sanity.io/old.pdf",
            free_pages=self.free_pages,
        )

    async def save_rendered(
        self,
        source: ReportSource,
        *,
        html: str,
        preview_end: int,
        rendered_from: str,
        pdf_url: str,
    ) -> bool:
        if self.superseded:
            return False
        self.saved.append((source.document_id, html, preview_end, rendered_from))
        self.pdfs.append(pdf_url)
        return True

    async def save_pdf(self, source: ReportSource, pdf_url: str) -> bool:
        if self.superseded:
            return False
        self.pdfs.append(pdf_url)
        return True

    async def upload_image(self, data: bytes, mime: str) -> str:
        self.uploaded.append((data, mime))
        kind = "files" if mime == "application/pdf" else "images"
        return f"https://cdn.sanity.io/{kind}/p/d/{len(self.uploaded)}.{mime.split('/')[1]}"


class _FakeRenderer:
    def __init__(self) -> None:
        self.rendered: list[str] = []
        self.printed: list[str] = []
        self.free_pages: list[int] = []

    async def render(self, html: str, *, free_pages: int = 1) -> str:
        self.rendered.append(html)
        self.free_pages.append(free_pages)
        return f"<flat>{html}</flat>"

    async def pdf(self, html: str) -> bytes:
        self.printed.append(html)
        return b"%PDF"


def _sync(*, source: _FakeSource, renderer: _FakeRenderer | None = None) -> ReportSync:
    return ReportSync(source=source, renderer=renderer or _FakeRenderer())


async def test_an_unpublished_or_deleted_report_is_dropped_from_the_cache() -> None:
    source = _FakeSource()
    await _sync(source=source).sync(slug=None, previous_slug="buyouts-in-the-gcc")
    assert source.refreshed == ["buyouts-in-the-gcc"]


async def test_a_renamed_slug_refreshes_the_old_and_the_new_one() -> None:
    source = _FakeSource(_report("new-slug"))
    await _sync(source=source).sync(slug="new-slug", previous_slug="old-slug")
    assert source.refreshed == ["old-slug", "new-slug"]


async def test_a_new_html_version_is_flattened_once_and_saved_back() -> None:
    source, renderer = _FakeSource(_report(), stale=True), _FakeRenderer()

    await _sync(source=source, renderer=renderer).sync(
        slug="buyouts-in-the-gcc", previous_slug=None
    )

    assert renderer.rendered == ["<p>x</p>"]
    flat = "<flat><p>x</p></flat>"
    preview_end = len(split_report(flat)[0])
    assert source.saved == [("id-buyouts-in-the-gcc", flat, preview_end, fingerprint("<p>x</p>"))]


async def test_an_already_flattened_version_is_not_rendered_again() -> None:
    """A title or pin edit must not spin up Chromium."""
    source, renderer = _FakeSource(_report()), _FakeRenderer()

    await _sync(source=source, renderer=renderer).sync(
        slug="buyouts-in-the-gcc", previous_slug=None
    )

    assert renderer.rendered == [] and source.saved == []


async def test_changing_only_the_free_pages_flattens_again() -> None:
    source, renderer = _FakeSource(_report(), free_pages=2), _FakeRenderer()

    await _sync(source=source, renderer=renderer).sync(
        slug="buyouts-in-the-gcc", previous_slug=None
    )

    assert renderer.free_pages == [2]
    assert source.saved[0][3] == fingerprint("<p>x</p>", 2)


async def test_a_render_superseded_by_a_newer_edit_is_dropped_and_touches_nothing() -> None:
    """Two quick publishes: the older render loses the revision check and must
    not then save over it; the newer edit's own webhook does that."""
    source = _FakeSource(_report(), stale=True)
    source.superseded = True

    await _sync(source=source).sync(slug="buyouts-in-the-gcc", previous_slug=None)

    assert source.saved == []


async def test_embedded_images_are_uploaded_once_and_swapped_before_the_split() -> None:
    uri = "data:image/png;base64,AAAA"
    html = f'<p>x</p><img src="{uri}"><img src="{uri}">'
    source = _FakeSource(replace(_report(), html=html), stale=True)

    await _sync(
        source=source,
    ).sync(slug="buyouts-in-the-gcc", previous_slug=None)

    assert [u for u in source.uploaded if u[1] == "image/png"] == [(b"\x00\x00\x00", "image/png")]
    _, saved, preview_end, _ = source.saved[0]
    assert "data:image" not in saved
    assert saved.count("https://cdn.sanity.io/images/p/d/1.png") == 2
    assert preview_end == len(split_report(saved)[0])


async def test_a_failed_image_upload_stops_the_sync_before_anything_is_saved() -> None:
    class _Failing(_FakeSource):
        async def upload_image(self, data: bytes, mime: str) -> str:
            raise RuntimeError("Sanity rejected the image")

    html = '<img src="data:image/png;base64,AAAA">'
    source = _Failing(replace(_report(), html=html), stale=True)

    with pytest.raises(RuntimeError):
        await _sync(source=source).sync(slug="buyouts-in-the-gcc", previous_slug=None)

    assert source.saved == []


async def test_a_new_version_is_printed_once_and_its_pdf_saved_with_it() -> None:
    source, renderer = _FakeSource(_report(), stale=True), _FakeRenderer()

    await _sync(source=source, renderer=renderer).sync(
        slug="buyouts-in-the-gcc", previous_slug=None
    )

    assert renderer.printed == ["<flat><p>x</p></flat>"], "the flattened report, not the paste"
    assert source.uploaded == [(b"%PDF", "application/pdf")]
    assert source.pdfs == ["https://cdn.sanity.io/files/p/d/1.pdf"]


async def test_a_failed_print_still_publishes_the_report_with_no_pdf() -> None:
    class _Broken(_FakeRenderer):
        async def pdf(self, html: str) -> bytes:
            raise TimeoutError

    source = _FakeSource(_report(), stale=True)

    done = await _sync(source=source, renderer=_Broken()).sync(
        slug="buyouts-in-the-gcc", previous_slug=None
    )

    assert done is False, "its saved job stays pending, so the sweeper prints it"
    assert source.pdfs == [""], "empty also clears the previous version's PDF"
    assert len(source.saved) == 1


async def test_a_flattened_report_without_a_pdf_is_printed_without_flattening_again() -> None:
    source, renderer = _FakeSource(_report(), unprinted=True), _FakeRenderer()

    await _sync(source=source, renderer=renderer).sync(
        slug="buyouts-in-the-gcc", previous_slug=None
    )

    assert renderer.rendered == [] and source.saved == []
    assert renderer.printed == ["<p>x</p>"]
    assert source.pdfs == ["https://cdn.sanity.io/files/p/d/1.pdf"]


async def test_a_report_that_already_has_its_pdf_is_not_printed_again() -> None:
    source, renderer = _FakeSource(_report()), _FakeRenderer()

    await _sync(source=source, renderer=renderer).sync(
        slug="buyouts-in-the-gcc", previous_slug=None
    )

    assert renderer.printed == [] and source.pdfs == []


class _FakeJobs:
    def __init__(self) -> None:
        self.finished: list[UUID] = []

    async def finish(self, job_id: UUID) -> None:
        self.finished.append(job_id)


def _job(slug: str | None = "buyouts-in-the-gcc") -> ReportSyncJob:
    return ReportSyncJob(id=uuid4(), slug=slug, previous_slug=None, attempt_count=2)


async def test_a_publish_job_for_a_report_deleted_since_finishes_without_rendering() -> None:
    """Published, the render lost, then deleted before the sweeper ran: nothing renders or saves."""
    source, renderer, jobs, job = _FakeSource(), _FakeRenderer(), _FakeJobs(), _job()

    await run_sync_job(_sync(source=source, renderer=renderer), jobs, job)

    assert renderer.rendered == [] and renderer.printed == []
    assert source.saved == [] and source.pdfs == []
    assert source.refreshed == ["buyouts-in-the-gcc"], "the cache drops the gone report"
    assert jobs.finished == [job.id]


async def test_a_job_whose_pdf_failed_stays_pending_until_a_later_run_prints_it() -> None:
    class _Broken(_FakeRenderer):
        async def pdf(self, html: str) -> bytes:
            raise TimeoutError

    jobs, job = _FakeJobs(), _job()
    stale = _FakeSource(_report(), stale=True)
    await run_sync_job(_sync(source=stale, renderer=_Broken()), jobs, job)
    assert jobs.finished == []

    # The sweeper's retry: the report is flattened now, only its PDF is missing.
    renderer = _FakeRenderer()
    unprinted = _FakeSource(_report(), unprinted=True)
    await run_sync_job(_sync(source=unprinted, renderer=renderer), jobs, job)

    assert renderer.rendered == [], "the retry prints only"
    assert unprinted.pdfs == ["https://cdn.sanity.io/files/p/d/1.pdf"]
    assert jobs.finished == [job.id]
