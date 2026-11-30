"""Sanity implementation of `ReportSourcePort`.

Page views read the CDN host, which has the Free plan's larger quota (1M
requests a month against the API host's 250k). The publish webhook reads the
uncached API host through `refresh`, because the CDN can still serve the old
document just after a publish.

Reads need no token: the dataset is public on the Free plan, and API
version 2025-02-19 defaults to the `published` perspective, so drafts never
leak. The one write, `save_rendered`, uses a write token. It stores the
flattened page in a hidden `renderedHtml` field. Readers only ever get that
field, never the pasted `html`: an unrendered bundle is a loader page whose
whole report sits in a script tag, so a report counts as published only once
it has been rendered. The webhook's filter ignores edits to `renderedHtml`,
so the write doesn't trigger a sync of its own.
"""

import json
import time
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

from app.modules.lead_magnets.domain.insights_report.report import ReportDocument, ReportSource
from app.modules.lead_magnets.providers.sanity.assets import upload_image
from app.modules.lead_magnets.providers.sanity.portable_text import Block, rich_report

# The webhook is pinned to the same version.
API_VERSION = "v2025-02-19"
_CACHE_TTL_S = 300
# Unknown slugs are cached too, so the cache must be bounded against slug-scanning.
_CACHE_MAX = 512
# An exported report is about 1 MB; the cap only stops a runaway file filling memory.
_HTML_FILE_MAX_BYTES = 20_000_000
_QUERY = (
    '*[_type == "report" && slug.current == $slug][0]{'
    '_id, "slug": slug.current, title, "html": renderedHtml, "previewEnd": renderedPreviewEnd, '
    '"interactiveUrl": select(interactive == true => htmlFile.asset->url), '
    '"pdfUrl": renderedPdf}'
)
_SOURCE_QUERY = (
    '*[_type == "report" && slug.current == $slug][0]{_id, _rev, title, bodyFormat, '
    '"body": body[]{..., _type == "image" => {"url": asset->url}}, html, '
    '"htmlFileUrl": htmlFile.asset->url, renderedFrom, renderedPdf, '
    '"freePages": coalesce(freePages, 1)}'
)


class _SanityReport(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    id: str = Field(alias="_id")
    slug: str
    title: str
    html: str | None = None
    preview_end: int | None = Field(default=None, alias="previewEnd")
    interactive_url: str | None = Field(default=None, alias="interactiveUrl")
    pdf_url: str | None = Field(default=None, alias="pdfUrl")


class _QueryResponse(BaseModel):
    result: _SanityReport | None = None


class _SanitySource(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    id: str = Field(alias="_id")
    rev: str = Field(alias="_rev")
    # Only a rich text report prints it; pasted HTML carries its own.
    title: str = ""
    # GROQ projects an unset field as null; reports made before the toggle are all pasted HTML.
    body_format: Literal["rich", "html"] | None = Field(default=None, alias="bodyFormat")
    body: list[Block] | None = None
    html: str | None = None
    html_file_url: str | None = Field(default=None, alias="htmlFileUrl")
    rendered_from: str | None = Field(default=None, alias="renderedFrom")
    rendered_pdf: str | None = Field(default=None, alias="renderedPdf")
    free_pages: int = Field(default=1, ge=1, alias="freePages")


class _SourceResponse(BaseModel):
    result: _SanitySource | None = None


class _RenderedFields(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    rendered_html: str = Field(alias="renderedHtml")
    rendered_preview_end: int = Field(alias="renderedPreviewEnd")
    rendered_from: str = Field(alias="renderedFrom")
    # Empty clears the previous version's PDF; `exclude_none` would drop a `None`.
    rendered_pdf: str = Field(alias="renderedPdf")


class _PdfField(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    rendered_pdf: str = Field(alias="renderedPdf")


class _Patch(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    # Sanity rejects the patch (409) if the document moved on since it was read.
    if_revision_id: str | None = Field(default=None, alias="ifRevisionID")
    set_: _RenderedFields | _PdfField = Field(alias="set")


class _PatchMutation(BaseModel):
    patch: _Patch


class _Mutations(BaseModel):
    mutations: list[_PatchMutation]


class SanityReportSource:
    def __init__(
        self, *, project_id: str, dataset: str, write_token: str = "", timeout_s: float = 30.0
    ) -> None:
        path = f"/{API_VERSION}/data/query/{dataset}"
        self._cdn_url = f"https://{project_id}.apicdn.sanity.io{path}"
        self._api_url = f"https://{project_id}.api.sanity.io{path}"
        self._mutate_url = f"https://{project_id}.api.sanity.io/{API_VERSION}/data/mutate/{dataset}"
        self._files_url = f"https://cdn.sanity.io/files/{project_id}/{dataset}/"
        self._assets_url = f"https://{project_id}.api.sanity.io/{API_VERSION}/assets"
        self._dataset = dataset
        self._write_token = write_token
        self._timeout_s = timeout_s
        # ponytail: per-process cache; a webhook refreshes one worker, the TTL bounds the rest.
        self._cache: dict[str, tuple[float, ReportDocument | None]] = {}

    async def get(self, slug: str) -> ReportDocument | None:
        cached = self._cache.get(slug)
        if cached is not None and cached[0] > time.monotonic():
            return cached[1]
        # Misses are cached too, or every unknown slug would hit Sanity on each page view.
        return self._store(slug, await self._fetch(self._cdn_url, slug))

    async def refresh(self, slug: str) -> ReportDocument | None:
        return self._store(slug, await self._fetch(self._api_url, slug))

    async def source(self, slug: str) -> ReportSource | None:
        response = await self._get(self._api_url, _SOURCE_QUERY, slug=slug)
        doc = _SourceResponse.model_validate_json(response.content).result
        if doc is None:
            return None
        if doc.body_format == "rich":
            html = rich_report(doc.title, doc.body or [])
        elif (doc.html and doc.html.strip()) or not doc.html_file_url:
            html = doc.html
        else:
            html = await self._download(doc.html_file_url)
        if not html:
            return None
        return ReportSource(
            document_id=doc.id,
            revision=doc.rev,
            html=html,
            rendered_from=doc.rendered_from,
            rendered_pdf=doc.rendered_pdf,
            free_pages=doc.free_pages,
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
        return await self._save(
            source,
            _RenderedFields(
                rendered_html=html,
                rendered_preview_end=preview_end,
                rendered_from=rendered_from,
                rendered_pdf=pdf_url,
            ),
        )

    async def save_pdf(self, source: ReportSource, pdf_url: str) -> bool:
        return await self._save(source, _PdfField(rendered_pdf=pdf_url))

    async def _save(self, source: ReportSource, fields: _RenderedFields | _PdfField) -> bool:
        patch = _Patch(id=source.document_id, if_revision_id=source.revision, set_=fields)
        response = await self._mutate(_Mutations(mutations=[_PatchMutation(patch=patch)]))
        if response.status_code == 409:
            return False
        response.raise_for_status()
        return True

    async def upload_image(self, data: bytes, mime: str) -> str:
        return await upload_image(
            assets_url=self._assets_url,
            dataset=self._dataset,
            write_token=self._write_token,
            data=data,
            mime=mime,
            timeout_s=self._timeout_s,
        )

    def _own_file(self, url: str | None) -> str | None:
        # The browser loads this URL into a frame, so it must be this dataset's own file.
        return url if url and url.startswith(self._files_url) else None

    async def _download(self, url: str) -> str:
        """Raises, not None: a failed fetch stops the sync before it unpublishes."""
        # Editors control the document, so only this dataset's own files are fetched.
        if not url.startswith(self._files_url):
            raise ValueError(f"report html file is not in {self._files_url}: {url}")
        async with httpx.AsyncClient(timeout=self._timeout_s, follow_redirects=False) as client:
            response = await client.get(url)
        response.raise_for_status()
        if len(response.content) > _HTML_FILE_MAX_BYTES:
            raise ValueError(f"report html file is over {_HTML_FILE_MAX_BYTES} bytes: {url}")
        return response.content.decode("utf-8", errors="replace")

    async def _mutate(self, body: _Mutations) -> httpx.Response:
        async with httpx.AsyncClient(timeout=self._timeout_s) as client:
            return await client.post(
                self._mutate_url,
                content=body.model_dump_json(by_alias=True, exclude_none=True),
                headers={
                    "Authorization": f"Bearer {self._write_token}",
                    "content-type": "application/json",
                },
            )

    def _store(self, slug: str, report: ReportDocument | None) -> ReportDocument | None:
        self._cache.pop(slug, None)
        if len(self._cache) >= _CACHE_MAX:
            del self._cache[next(iter(self._cache))]  # oldest write first
        self._cache[slug] = (time.monotonic() + _CACHE_TTL_S, report)
        return report

    async def _get(self, url: str, query: str, **params: str) -> httpx.Response:
        query_params = {"query": query} | {f"${k}": json.dumps(v) for k, v in params.items()}
        async with httpx.AsyncClient(timeout=self._timeout_s) as client:
            response = await client.get(url, params=query_params)
        response.raise_for_status()
        return response

    async def _fetch(self, url: str, slug: str) -> ReportDocument | None:
        response = await self._get(url, _QUERY, slug=slug)
        doc = _QueryResponse.model_validate_json(response.content).result
        if doc is None or doc.html is None or doc.preview_end is None:
            return None
        return ReportDocument(
            slug=doc.slug,
            title=doc.title,
            html=doc.html,
            document_id=doc.id,
            preview_end=doc.preview_end,
            interactive_url=self._own_file(doc.interactive_url),
            pdf_url=self._own_file(doc.pdf_url),
        )
