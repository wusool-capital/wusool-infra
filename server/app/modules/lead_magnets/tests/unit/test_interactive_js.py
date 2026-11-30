"""`shared/interactive.js` in a real browser, against a miniature bundle that swaps its page
in after load, as the design-tool exports do. Skipped where Chromium isn't installed.
"""

import asyncio

from playwright.async_api import async_playwright

from app.modules.lead_magnets.api.static import static_dir
from app.modules.lead_magnets.tests.unit.test_report_renderer import _require_chromium

_BUNDLE = """<!DOCTYPE html><html><head><meta charset="utf-8"></head><body>
<div id="root"></div><script>
  setTimeout(() => {
    document.getElementById('root').innerHTML =
      '<main style="padding:40px"><section id="beat-1"><p>NOT THIS ONE</p>' +
      '<figure><div id="chart" style="height:120px">THE CHART</div><p>caption</p></figure>' +
      '</section><section id="beat-2"><p>OTHER SECTION</p></section></main>';
  }, 150);
</script></body></html>"""
_PAGE = '<!doctype html><body><div id="host"></div></body>'


async def test_a_chart_is_shown_alone_with_its_own_content_and_its_height_reported() -> None:
    await _require_chromium()
    loader = (static_dir() / "shared" / "interactive.js").read_text(encoding="utf-8")

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        page = await browser.new_page()
        await page.route(
            "http://test.local/page", lambda r: r.fulfill(content_type="text/html", body=_PAGE)
        )
        await page.route(
            "http://test.local/bundle.html",
            lambda r: r.fulfill(
                content_type="text/html", body=_BUNDLE, headers={"access-control-allow-origin": "*"}
            ),
        )
        await page.goto("http://test.local/page")
        await page.add_script_tag(content=loader)
        await page.evaluate(
            """() => WusoolInteractive
              .mount(document.getElementById('host'), 'http://test.local/bundle.html', 'beat-1#0')
              .then((f) => new Promise((resolve) => f.addEventListener('ready', resolve)))"""
        )
        await asyncio.sleep(0.6)
        frame = next(f for f in page.frames if f != page.main_frame)
        shown = await frame.evaluate(
            """() => ({
              chart: document.getElementById('chart').getBoundingClientRect().height,
              caption: document.querySelector('figure p').getBoundingClientRect().height > 0,
              sibling: getComputedStyle(document.querySelector('#beat-1 > p')).display,
              other: getComputedStyle(document.getElementById('beat-2')).display,
              compat: document.compatMode,
              cookie: (() => {
                try { document.cookie; return 'readable' } catch (e) { return 'blocked' }
              })(),
            })"""
        )
        frame_height = await page.evaluate("document.querySelector('iframe').offsetHeight")
        await browser.close()

    assert shown["chart"] == 120 and shown["caption"], "the chart's own content must stay visible"
    assert shown["sibling"] == "none" and shown["other"] == "none"
    assert shown["compat"] == "CSS1Compat", "the script went ahead of the doctype"
    assert shown["cookie"] == "blocked", "the frame must not share the page's origin"
    assert 120 < frame_height < 220, "the frame follows the chart, not its starting height"


async def test_a_chart_that_never_draws_leaves_no_gap_in_the_page() -> None:
    await _require_chromium()
    loader = (static_dir() / "shared" / "interactive.js").read_text(encoding="utf-8")

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        page = await browser.new_page()
        await page.route(
            "http://test.local/page", lambda r: r.fulfill(content_type="text/html", body=_PAGE)
        )
        await page.route(
            "http://test.local/bundle.html",
            lambda r: r.fulfill(
                content_type="text/html", body=_BUNDLE, headers={"access-control-allow-origin": "*"}
            ),
        )
        await page.goto("http://test.local/page")
        await page.add_script_tag(content=loader)
        # `beat-9` is not in the bundle, so the frame can never report a height.
        await page.evaluate(
            "() => WusoolInteractive.mount(document.getElementById('host'), "
            "'http://test.local/bundle.html', 'beat-9#0')"
        )
        await asyncio.sleep(1.2)
        host_height = await page.evaluate("document.getElementById('host').offsetHeight")
        await browser.close()

    assert host_height == 0


_GREEDY = """<!DOCTYPE html><html><head><meta charset="utf-8"></head><body><p>tiny</p><script>
  setInterval(() => parent.postMessage({type: 'wusool:frame-height', height: 9e9}, '*'), 50);
</script></body></html>"""


async def test_a_bundle_cannot_ask_for_an_absurd_frame_height() -> None:
    await _require_chromium()
    loader = (static_dir() / "shared" / "interactive.js").read_text(encoding="utf-8")

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        page = await browser.new_page()
        await page.route(
            "http://test.local/page", lambda r: r.fulfill(content_type="text/html", body=_PAGE)
        )
        await page.route(
            "http://test.local/bundle.html",
            lambda r: r.fulfill(
                content_type="text/html", body=_GREEDY, headers={"access-control-allow-origin": "*"}
            ),
        )
        await page.goto("http://test.local/page")
        await page.add_script_tag(content=loader)
        await page.evaluate(
            "() => WusoolInteractive.mount(document.getElementById('host'), "
            "'http://test.local/bundle.html')"
        )
        await asyncio.sleep(1)
        height = await page.evaluate("document.querySelector('iframe').offsetHeight")
        await browser.close()

    assert height == 200000


# The report viewer of a design-tool export: a doc-page with its own padding, a floor of
# 100vh (the frame's height, in here), and fixed A4 pages swapped in after load.
_FIXED_PAGES = """<!DOCTYPE html><html><head><meta charset="utf-8"><style>
html,body,#root{height:100%;margin:0}
doc-page{display:block;padding:48px 24px;min-height:100vh;background:#f5f5f4}
section.page{width:794px;height:1123px;margin:0 auto 24px;background:#fff}
</style></head><body><div id="root"></div><script>
  setTimeout(() => {
    document.getElementById('root').innerHTML =
      '<doc-page><section class="page"></section><section class="page"></section>' +
      '<section class="page"></section></doc-page>';
  }, 150);
</script></body></html>"""
_REFLOWING = """<!DOCTYPE html><html><head><meta charset="utf-8"></head><body><script>
  setTimeout(() => {
    document.body.innerHTML =
      '<main><p>' + 'A reflowing line of text. '.repeat(400) + '</p></main>';
  }, 150);
</script></body></html>"""
_REPORT_HOST = '<!doctype html><body style="margin:0"><div id="host"></div></body>'


async def _mount_report(width: int, bundle: str) -> dict[str, float]:
    """Mounts `bundle` as a whole report in a host `width` px wide, and measures it once settled."""
    loader = (static_dir() / "shared" / "interactive.js").read_text(encoding="utf-8")
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        page = await browser.new_page(viewport={"width": width, "height": 800})
        await page.route(
            "http://test.local/page",
            lambda r: r.fulfill(content_type="text/html", body=_REPORT_HOST),
        )
        await page.route(
            "http://test.local/bundle.html",
            lambda r: r.fulfill(
                content_type="text/html", body=bundle, headers={"access-control-allow-origin": "*"}
            ),
        )
        await page.goto("http://test.local/page")
        await page.add_script_tag(content=loader)
        await page.evaluate(
            """() => WusoolInteractive
              .mount(document.getElementById('host'), 'http://test.local/bundle.html')
              .then((f) => new Promise((resolve) => f.addEventListener('ready', resolve)))"""
        )
        await asyncio.sleep(1)
        first = await page.evaluate("document.querySelector('iframe').offsetHeight")
        await asyncio.sleep(1)
        frame = next(f for f in page.frames if f != page.main_frame)
        measured = await frame.evaluate(
            """() => {
              const p = document.querySelector('section.page');
              return {
                page: p ? p.getBoundingClientRect().width : 0,
                transform: document.body.style.transform,
                content: document.body.scrollHeight,
              };
            }"""
        )
        height = await page.evaluate("document.querySelector('iframe').offsetHeight")
        await browser.close()
    return {**measured, "frame": height, "stable": first == height}


async def test_a_fixed_width_report_scales_up_to_fill_the_frame_like_the_static_copy() -> None:
    await _require_chromium()

    m = await _mount_report(1200, _FIXED_PAGES)

    scale = 1200 / (794 + 48)
    assert abs(m["page"] - 794 * scale) < 2, (
        "the 794px page fills the frame less its viewer padding"
    )
    assert abs(m["frame"] - m["content"] * scale) < 3, "the frame is as tall as the scaled report"
    assert m["stable"], "scaling up must not feed the frame's height back into itself"


async def test_a_fixed_width_report_scales_down_on_a_phone() -> None:
    await _require_chromium()

    m = await _mount_report(400, _FIXED_PAGES)

    assert abs(m["page"] - 794 * 400 / 842) < 2
    assert m["stable"]


async def test_a_reflowing_report_stays_at_one_to_one() -> None:
    await _require_chromium()

    m = await _mount_report(1200, _REFLOWING)

    assert m["transform"] == "", "reflowing HTML takes the frame's width, so nothing scales"
