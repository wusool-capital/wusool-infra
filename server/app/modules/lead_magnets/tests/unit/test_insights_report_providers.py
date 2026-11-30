"""The Sanity reader, the Sanity webhook signature guard, and the Webflow card
mapping, each against recorded response shapes through `httpx.MockTransport`.
The Webflow collection below is a trimmed copy of the live Reports schema."""

import base64
import functools
import hashlib
import hmac
import json
import time
from collections.abc import Callable

import httpx
import pytest
from pydantic import ValidationError

from app.modules.lead_magnets.api.dependencies import is_valid_sanity_signature
from app.modules.lead_magnets.domain.insights_report.report import ReportSource
from app.modules.lead_magnets.domain.insights_report.split import split_report
from app.modules.lead_magnets.providers.sanity.report_source import SanityReportSource

_SANITY_REPORT = {
    "_id": "doc-1",
    "slug": "buyouts-in-the-gcc",
    "title": "Buyouts in the GCC",
    "html": "<p>Body</p>",
    "previewEnd": 5,
    "pdfUrl": "https://cdn.sanity.io/files/p/production/report.pdf",
}


def _use_transport(monkeypatch: pytest.MonkeyPatch, handler) -> None:
    patched = functools.partial(httpx.AsyncClient, transport=httpx.MockTransport(handler))
    monkeypatch.setattr(httpx, "AsyncClient", patched)


async def test_sanity_report_is_parsed_and_cached(monkeypatch) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"result": _SANITY_REPORT, "ms": 3})

    _use_transport(monkeypatch, handler)
    source = SanityReportSource(project_id="p", dataset="production")

    report = await source.get("buyouts-in-the-gcc")
    await source.get("buyouts-in-the-gcc")

    assert report is not None and report.title == "Buyouts in the GCC"
    assert report.pdf_url == "https://cdn.sanity.io/files/p/production/report.pdf"
    assert len(requests) == 1, "the second read comes from the cache"
    assert requests[0].url.host == "p.apicdn.sanity.io", "page views use the CDN quota"
    assert requests[0].url.params["$slug"] == '"buyouts-in-the-gcc"'


_OWN_FILE = "https://cdn.sanity.io/files/p/production/a-live.html"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (_OWN_FILE, _OWN_FILE),
        ("https://evil.example/files/p/production/a-live.html", None),
        ("https://cdn.sanity.io/files/other/production/a-live.html", None),
        (None, None),
    ],
)
async def test_the_live_file_is_only_exposed_when_it_is_the_datasets_own(
    monkeypatch, url: str | None, expected: str | None
) -> None:
    doc = {**_SANITY_REPORT, "interactiveUrl": url}
    _use_transport(monkeypatch, lambda request: httpx.Response(200, json={"result": doc}))
    source = SanityReportSource(project_id="p", dataset="production")

    report = await source.get("buyouts-in-the-gcc")

    assert report is not None and report.interactive_url == expected


async def test_misses_are_cached_and_refresh_reads_fresh_into_the_cache(monkeypatch) -> None:
    hosts: list[str] = []
    published = False

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        return httpx.Response(200, json={"result": _SANITY_REPORT if published else None})

    _use_transport(monkeypatch, handler)
    source = SanityReportSource(project_id="p", dataset="production")

    assert await source.get("buyouts-in-the-gcc") is None
    assert await source.get("buyouts-in-the-gcc") is None
    published = True
    assert await source.refresh("buyouts-in-the-gcc") is not None
    assert await source.get("buyouts-in-the-gcc") is not None
    assert hosts == ["p.apicdn.sanity.io", "p.api.sanity.io"]


def _sign(body: bytes, secret: str, timestamp: str | None = None) -> str:
    timestamp = timestamp or str(int(time.time() * 1000))
    digest = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).digest()
    return f"t={timestamp},v1=" + base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def test_webhook_signature_matches_sanitys_format() -> None:
    body = json.dumps({"slug": "a"}).encode()

    assert is_valid_sanity_signature(body, _sign(body, "s3cret"), "s3cret")
    assert not is_valid_sanity_signature(body, _sign(body, "other"), "s3cret")
    assert not is_valid_sanity_signature(body + b" ", _sign(body, "s3cret"), "s3cret")
    assert not is_valid_sanity_signature(body, None, "s3cret")
    assert not is_valid_sanity_signature(body, "garbage", "s3cret")
    assert not is_valid_sanity_signature(body, _sign(body, ""), "")


def test_a_signature_older_than_ten_minutes_is_a_replay() -> None:
    body = b'{"slug": "a"}'
    now_ms = int(time.time() * 1000)
    eleven_minutes_ago = str(now_ms - 11 * 60 * 1000)
    one_retry_later = str(now_ms - 60 * 1000)

    assert not is_valid_sanity_signature(body, _sign(body, "s", eleven_minutes_ago), "s")
    assert is_valid_sanity_signature(body, _sign(body, "s", one_retry_later), "s")


async def test_the_report_cache_is_bounded(monkeypatch) -> None:
    from app.modules.lead_magnets.providers.sanity import report_source

    monkeypatch.setattr(report_source, "_CACHE_MAX", 3)
    _use_transport(monkeypatch, lambda request: httpx.Response(200, json={"result": None}))
    source = SanityReportSource(project_id="p", dataset="production")

    for n in range(10):
        await source.get(f"scan-{n}")

    assert list(source._cache) == ["scan-7", "scan-8", "scan-9"]


async def test_readers_only_ever_get_the_flattened_html(monkeypatch) -> None:
    """An unrendered bundle is a loader page with the whole report in a
    script tag; until it is rendered, the report is not served at all."""
    queries: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        queries.append(request.url.params["query"])
        return httpx.Response(200, json={"result": {**_SANITY_REPORT, "html": None}})

    _use_transport(monkeypatch, handler)
    report = await SanityReportSource(project_id="p", dataset="production").get("r")

    assert report is None
    assert '"html": renderedHtml' in queries[0]


async def test_source_reads_the_pasted_html_and_its_rendered_version(monkeypatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "p.api.sanity.io", "never the possibly-stale CDN"
        result = {"_id": "doc-1", "_rev": "r1", "html": "<p>raw</p>", "renderedFrom": "abc"}
        return httpx.Response(200, json={"result": result})

    _use_transport(monkeypatch, handler)
    source = await SanityReportSource(project_id="p", dataset="production").source("r")

    assert source is not None
    assert (source.document_id, source.revision, source.rendered_from) == ("doc-1", "r1", "abc")
    assert source.rendered_pdf is None


async def test_source_carries_the_free_pages_and_locks_a_rich_report_at_75_percent(
    monkeypatch,
) -> None:
    paragraphs = [
        {"_type": "block", "children": [{"text": f"Para {n} " + "w " * 20}]} for n in range(1, 9)
    ]
    docs = iter(
        [
            {"_id": "d", "_rev": "r", "html": "<p>x</p>", "freePages": 3},
            {"_id": "d", "_rev": "r", "bodyFormat": "rich", "body": paragraphs},
        ]
    )
    queries: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        queries.append(request.url.params["query"])
        return httpx.Response(200, json={"result": next(docs)})

    _use_transport(monkeypatch, handler)
    reports = SanityReportSource(project_id="p", dataset="production")

    pasted = await reports.source("r")
    rich = await reports.source("r")

    assert pasted is not None and pasted.free_pages == 3
    assert "coalesce(freePages, 1)" in queries[0] and "lockedPercent" not in queries[0]
    assert rich is not None
    preview, _ = split_report(rich.html)
    assert "Para 1 " in preview and "Para 8 " not in preview, "75% is locked"


_FILE_URL = "https://cdn.sanity.io/files/p/production/abc.html"


def _file_handler(
    file: httpx.Response, **doc: str
) -> tuple[list[str], Callable[[httpx.Request], httpx.Response]]:
    """Serves one source document, and `file` for any other host."""
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        if request.url.host == "p.api.sanity.io":
            return httpx.Response(200, json={"result": {"_id": "d", "_rev": "r", **doc}})
        return file

    return hosts, handler


async def test_source_downloads_the_html_file_when_nothing_is_pasted(monkeypatch) -> None:
    hosts, handler = _file_handler(
        httpx.Response(200, content=b"<p>from file \xe2\x9c\x93</p>"), htmlFileUrl=_FILE_URL
    )
    _use_transport(monkeypatch, handler)

    source = await SanityReportSource(project_id="p", dataset="production").source("r")

    assert source is not None and source.html == "<p>from file ✓</p>"
    assert hosts == ["p.api.sanity.io", "cdn.sanity.io"]


async def test_whitespace_left_in_the_paste_box_still_uses_the_file(monkeypatch) -> None:
    hosts, handler = _file_handler(
        httpx.Response(200, content=b"<p>from file</p>"), html="\n ", htmlFileUrl=_FILE_URL
    )
    _use_transport(monkeypatch, handler)

    source = await SanityReportSource(project_id="p", dataset="production").source("r")

    assert source is not None and source.html == "<p>from file</p>"


async def test_source_prefers_pasted_html_over_the_file(monkeypatch) -> None:
    hosts, handler = _file_handler(httpx.Response(500), html="<p>pasted</p>", htmlFileUrl=_FILE_URL)
    _use_transport(monkeypatch, handler)

    source = await SanityReportSource(project_id="p", dataset="production").source("r")

    assert source is not None and source.html == "<p>pasted</p>"
    assert hosts == ["p.api.sanity.io"]


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/files/p/production/abc.html",
        "https://cdn.sanity.io/files/other-project/production/abc.html",
    ],
)
async def test_source_refuses_html_files_outside_its_own_dataset(monkeypatch, url) -> None:
    hosts, handler = _file_handler(httpx.Response(200, content=b"<p>x</p>"), htmlFileUrl=url)
    _use_transport(monkeypatch, handler)

    with pytest.raises(ValueError, match="not in"):
        await SanityReportSource(project_id="p", dataset="production").source("r")
    assert hosts == ["p.api.sanity.io"], "never fetched"


@pytest.mark.parametrize("status", [302, 404, 503])
async def test_a_failed_html_file_download_raises_instead_of_unpublishing(
    monkeypatch, status
) -> None:
    """Returning None would let the sync unpublish a report that has no render yet."""
    _, handler = _file_handler(
        httpx.Response(status, headers={"location": "https://x"}), htmlFileUrl=_FILE_URL
    )
    _use_transport(monkeypatch, handler)

    with pytest.raises(httpx.HTTPStatusError):
        await SanityReportSource(project_id="p", dataset="production").source("r")


async def test_an_oversized_html_file_is_refused(monkeypatch) -> None:
    from app.modules.lead_magnets.providers.sanity import report_source

    monkeypatch.setattr(report_source, "_HTML_FILE_MAX_BYTES", 10)
    _, handler = _file_handler(
        httpx.Response(200, content=b"<p>" + b"x" * 20 + b"</p>"), htmlFileUrl=_FILE_URL
    )
    _use_transport(monkeypatch, handler)

    with pytest.raises(ValueError, match="over"):
        await SanityReportSource(project_id="p", dataset="production").source("r")


async def test_free_pages_below_one_is_rejected_before_rendering(monkeypatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        doc = {"_id": "d", "_rev": "r", "html": "<p>x</p>", "freePages": 0}
        return httpx.Response(200, json={"result": doc})

    _use_transport(monkeypatch, handler)

    with pytest.raises(ValidationError):
        await SanityReportSource(project_id="p", dataset="production").source("r")


async def test_save_rendered_is_guarded_by_the_revision_it_read(monkeypatch) -> None:
    sent: list[httpx.Request] = []
    status = 200

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(status, json={})

    _use_transport(monkeypatch, handler)
    store = SanityReportSource(project_id="p", dataset="production", write_token="tok")
    read = ReportSource(document_id="doc-1", revision="r1", html="<p>raw</p>", rendered_from=None)

    assert await store.save_rendered(
        read, html="<p>flat</p>", preview_end=3, rendered_from="abc", pdf_url="https://cdn/x.pdf"
    )
    status = 409
    assert not await store.save_rendered(
        read, html="<p>x</p>", preview_end=1, rendered_from="d", pdf_url=""
    )

    request = sent[0]
    assert request.url.path == "/v2025-02-19/data/mutate/production"
    assert request.headers["authorization"] == "Bearer tok"
    assert json.loads(request.content) == {
        "mutations": [
            {
                "patch": {
                    "id": "doc-1",
                    "ifRevisionID": "r1",
                    "set": {
                        "renderedHtml": "<p>flat</p>",
                        "renderedPreviewEnd": 3,
                        "renderedFrom": "abc",
                        "renderedPdf": "https://cdn/x.pdf",
                    },
                }
            }
        ]
    }


async def test_save_pdf_sets_only_the_pdf_guarded_by_the_revision_it_read(monkeypatch) -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={})

    _use_transport(monkeypatch, handler)
    store = SanityReportSource(project_id="p", dataset="production", write_token="tok")
    read = ReportSource(document_id="doc-1", revision="r1", html="<p>raw</p>", rendered_from="abc")

    assert await store.save_pdf(read, "https://cdn/x.pdf")

    patch = json.loads(sent[0].content)["mutations"][0]["patch"]
    assert patch == {
        "id": "doc-1",
        "ifRevisionID": "r1",
        "set": {"renderedPdf": "https://cdn/x.pdf"},
    }


async def test_the_pdf_is_read_back_and_only_this_datasets_own_files_are_served(
    monkeypatch,
) -> None:
    own = "https://cdn.sanity.io/files/p/production/abc.pdf"
    docs = iter(
        [
            {**_SANITY_REPORT, "pdfUrl": own},
            {**_SANITY_REPORT, "pdfUrl": "https://evil.example/x.pdf"},
            {**_SANITY_REPORT, "pdfUrl": ""},
        ]
    )
    _use_transport(monkeypatch, lambda request: httpx.Response(200, json={"result": next(docs)}))
    store = SanityReportSource(project_id="p", dataset="production")

    assert [(await store.refresh(f"r{n}")).pdf_url for n in range(3)] == [own, None, None]


@pytest.mark.parametrize(("mime", "kind"), [("image/png", "images"), ("image/avif", "files")])
async def test_upload_image_posts_raw_bytes_and_returns_the_cdn_url(
    monkeypatch, mime: str, kind: str
) -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"document": {"url": "https://cdn.sanity.io/x"}})

    _use_transport(monkeypatch, handler)
    store = SanityReportSource(project_id="p", dataset="production", write_token="tok")

    assert await store.upload_image(b"bytes", mime) == "https://cdn.sanity.io/x"
    assert sent[0].url.path == f"/v2025-02-19/assets/{kind}/production"
    assert sent[0].headers["authorization"] == "Bearer tok"
    assert sent[0].headers["content-type"] == mime
    assert sent[0].content == b"bytes"


async def test_a_rejected_image_upload_raises(monkeypatch) -> None:
    _use_transport(monkeypatch, lambda request: httpx.Response(400, json={}))
    store = SanityReportSource(project_id="p", dataset="production", write_token="tok")

    with pytest.raises(httpx.HTTPStatusError):
        await store.upload_image(b"bytes", "image/png")


def test_report_query_asks_only_for_what_readers_are_served() -> None:
    from app.modules.lead_magnets.providers.sanity.report_source import _QUERY

    for field in ("renderedHtml", "renderedPreviewEnd", "renderedPdf", "htmlFile"):
        assert field in _QUERY
    for old in ("cover", "cta", "banner", "silo", "seoTitle", "excerpt"):
        assert old not in _QUERY, "those fed the Webflow card, which is gone"
