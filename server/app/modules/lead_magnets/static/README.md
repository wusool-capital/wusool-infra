# static

The five tool pages, `embed.js`, and their extracted images.

**All five tools are in.** Benchmark, readiness and valuation were ported
from live tools and repointed; buyers is genuinely new — the Buyer Network
never had a custom tool page, only a Tally form, so there was nothing to
port. Its 9 fields plus consent match `BuyerApplyRequest` exactly. Two of
its select fields (`org_type`, `sector_focus`) are a plain, searchable,
click-to-toggle widget of `<div class="ms-opt">` rows — no JS picker
library, no custom chip UI — rather than a native `<select multiple>`,
which needs ctrl/cmd+click to pick more than one option and isn't
discoverable in a public lead form. `target_geography` is single-select (a
plain `<select>`) — an applicant only ever targets one geography per
application — but the request/Attio field is still a list under the hood,
since Attio's own `target_geography` attribute is multiselect-typed; the
page just always sends a one-item list. Every option across all three
fields is generated from the same live Python option sets
(`domain/buyer_network/buyer_network.py`,
`domain/shared/sector_options.py`) rather than hand-typed, so there is
nothing to transcribe wrong. `test_buyers_select_options_match_the_live_validation_sets`
pins that the page and the domain module's option sets stay identical —
these fields aren't validated by the request schema (only the background
Attio write checks them), so a typo'd option here would otherwise record
the lead and then silently fail to land in the CRM.

Each split at legal boundaries — benchmark and valuation had their own
`/* SECTION */`-style comments to cut at; readiness and valuation's
`20-helpers.js`/`40-main.js` split had none, so those are one file per
function group instead. Valuation stays coarser than the other two per the
plan: `10-data.js` is ~180KB of pure data literals (`MA_RAW`, `VC_RAW`,
`PUBLIC_COMPS`, `DAMODARAN_WACC`, sector maps) as a **plain** `<script src>`
— no JSX, so transpiling it would be pure waste — while `20-helpers.js`,
`30-components.js` and `40-main.js` carry `type="text/babel"` like the
original monolith did. Splitting the ~180KB of React/JSX further than
that buys nothing and adds N more silent-Babel-failure surfaces for no
reason; see "Honest cost" in the migration plan.

Each tool's one embedded image is extracted to `img/`, and every AI/submit
call is repointed off the old Render relays (`dopamine-relay`,
`wusool-benchmark`) at this module's own endpoints. Valuation's repoint is
the biggest of the three: the live tool fired five independent client-
composed Claude calls across its lifecycle (enrich, a loading-screen
teaser, the full strategic read, the M&A readiness scorecard, and dynamic
comps); the backend consolidates these into three — `/enrich`, `/analyze`
(sector judgement, discounts, DCF overrides, the strategic read *and* the
readiness scorecard, merged), and `/compare` — fired from `App()`'s own
`useEffect`s instead of five separate component-level fetches. `pushLeadToAttio`,
`DynamicCompsLoader`, `callClaude`, `RELAY_BASE`, and the loading-screen
teaser's own abbreviated fetch are all deleted outright; `StrategicAnalysis`
and `FundraiseReadiness` become prop-driven (`analysis`/`fundraise`) instead
of firing their own requests, reading the one shared `/analyze` result.
`generateStrategicAnalysis` (the client's own deterministic port) survives
only as `LockedPreview`'s synchronous fallback while `/analyze` is still in
flight — everywhere else, `/analyze`'s own server-side fallback
(`domain/valuation/strategic_analysis.py`) already covers the failure case,
so nothing client-side needs to re-derive it.

One field the backend's `/analyze` schema accepts but the page deliberately
never sends: `AnalyzeRequest.website_text` (the client-side scraping that
ever populated it was already dead in the live tool before this migration).
`test_static_contract.py` pins that omission, so a second missing field
still fails the test.

The analyst pass (AZM-129) uses the rest of `/analyze`'s response:
`sector_fit`, `effective_sector`, `rationale`, `discounts`, `dcf` and the two
search-term lists. The reveal is staged, as in the design:
- Results appear after the 10s loading screen, built from the sector tables
  and the local strategic read, with a "Preliminary" badge and a progress
  bar.
- When `/analyze` and `/compare` settle, the figures refine in place and the
  badge flips to "Done".
- `ANALYST_TIMEOUT_MS` is a watchdog: past it, the page settles on the
  preliminary figures.

A poor sector fit
shows an amber "Sector reclassified" note. When the input can't identify
the business, `/analyze` drops every reclassification and override field, so
the page keeps the visitor's sector and the standard valuation. That covers
a blank description, and the model's own `enough_information: false`.

`/submit-lead` fires when stage 2 settles, not at gate submit. It carries the comps, discounts, DCF
assumptions and search terms, so the valuation Attio stores is built from
the same inputs. A visitor who closes the tab
before stage 2 settles is still recorded, from a `pagehide` handler, using
whatever inputs have arrived by then. The server caps the analyst's search
terms (10 terms, 100 characters each) without rejecting the request.

The valuation maths copies the AZM-129 design file, including where it
differs from the server. So the on-screen figures and the Attio figure are
not expected to match:
- The locked summary's DCF is undiscounted.
- Its trading comps use 50% (65% if EBITDA is negative) on static peers and
  30% (50%) on `/compare` peers.
- Its transaction comps use a fixed 40%/20%.
- After unlock, `DCFModule` applies an editable illiquidity discount
  (default `DLOM_PCT`), and `TradingComps` defaults to 50% unless the
  analyst gave a discount.
- The server applies a fixed 30% DLOM and one analyst discount pair to both
  comps methods.

One place deliberately departs from the design: `TransactionComps` and
`IndustryResearch` match deals and rounds on the analyst's search terms, as
the summary and the server do. They re-match if the terms land after unlock.
The design matches on the tag alone there, which shows 0 deals for a
reclassified company.

One simplification, noted rather than hidden: `StrategicAnalysis`'s
"AI-powered" badge and "Based on X's profile" vs. "Sector benchmarks"
copy used to reflect whether Claude's call actually succeeded. `/analyze`'s
response shape does not distinguish a Bedrock success from its own
deterministic fallback, so the client now always shows the AI-powered
copy. The fallback content is a verified byte-for-byte port of the live
tool's own local-fallback text, so this undersells a fallback response as
AI-generated in the rare case Bedrock fails — cosmetic, not a data
correctness issue.

Two dead-code findings bigger than the plan's own notes flagged, deleted
here rather than carried forward: the whole "WUSOOL CAPITAL NAV"/"FOOTER"
CSS block (59 lines — not just `footer-section`/`navbar-inner`, the *entire*
Webflow-exported nav/footer chrome, since the page never renders any
Webflow markup at all) had zero JSX usages of any class in it; and the one
inline image on `.footer-gradient-bg` was a 122.5KB JPEG mislabeled
`image/png`, on a class also never referenced in any JSX. Verified by grep
before deleting, not assumed from the plan's shorthand description of them.

```
benchmark/
  index.html
  00-styles.css
  10-config.js  20-data.js  30-helpers.js  40-scoring.js  50-narrative.js  60-render.js
                # 20-data.js is the fallback copy: GET /benchmark/20-data.js serves the
                # page's data from the benchmark_data tables and shadows this file
readiness/
  index.html
  00-styles.css
  10-state.js  20-nav.js  30-submit.js  40-results.js
valuation/
  index.html
  00-styles.css
  10-data.js          # plain <script src>, no JSX
  20-helpers.js  30-components.js  40-main.js   # type="text/babel"
buyers/
  index.html
  00-styles.css
  10-main.js
get-started/
  index.html
  00-styles.css
  10-main.js
embed.js
report/
  index.html
  00-styles.css
  10-main.js          # the gated insights report page, at /report/
architecture/
  index.html          # platform architecture diagram, copied from docs/internal/architecture
img/<sha8>.<ext>       # shared across tools — logo dedupes by content hash
shared/height.js        # ResizeObserver on <body> -> parent.postMessage, every tool includes it
shared/submission-id.js # one id per page load, every tool includes it
shared/analytics.js    # consent-gated PostHog tracking, every tool page
shared/interactive.js  # mounts an exported bundle in a sandboxed frame
```

Every `<script src>`/`<link href>` carries a hand-bumped `?v=1` cache-buster
(bump on any content change to that file — `.js`/`.css` are `max-age=60`,
so without it a deploy has a 60-second window where old JS can pair with
new HTML). Every `<script src>` also carries `onerror="window.__lmFail=1"`,
which a per-page sentinel checks to swap in a plain-text fallback message.
Benchmark, readiness and buyers check it in one final inline `<script>`
right after their `<script src>` tags (`typeof render === "function"` /
`typeof submitBuyerForm === "function"`); valuation cannot do that —
Babel's script loading is async, so a plain script placed immediately
after the `type="text/babel"` tags would run before Babel has even
fetched them, always finding nothing. Its check lives instead as the last
statement in `40-main.js` itself (also `type="text/babel"`, so it executes
in the correct order): a few seconds after the
`ReactDOM.createRoot(...).render()` call, if `#root` never got a child,
show `#lm-fallback`. This is also the one page-load failure mode `onerror`
genuinely cannot catch on its own — a bad slice that Babel fetches fine
(HTTP 200) but fails to *compile* throws inside the transpiler, never
firing `onerror` at all.
`tests/unit/test_static_contract.py` and
`tests/unit/test_embed_js.py` pin the parts of this that are mechanically
checkable: every ref resolves to a real file, no page still carries a
base64 image, and the outbound payload field names match the request
schema.

Each tool is fully self-contained under its own folder, `index.html` included — the
same grouping this module's Python layers already use
(`domain/valuation/`, `application/valuation/`, `api/valuation/`). `img/` and `shared/`
sit as siblings at `static/` root because they're used by more than one tool; nothing
single-tool belongs there.

Three things the import has to do, not just a copy:

- **Extract the inline base64 images** to `img/<sha8>.<ext>` and rewrite each
  `src`, and delete anything genuinely unused rather than extracting it —
  valuation's own logo image turned out to be byte-identical to readiness's
  (shared for free, `img/` gained no new file for it), and its one other
  image was a dead 122.5KB JPEG nothing ever referenced. Content-addressed
  names are what make the year-long `Cache-Control` in `api/static.py`
  safe. Commit the rewritten HTML only, never both forms. Valuation's total
  served weight (`index.html` + its 5 split files) is 327KB against the
  original single file's 564KB — the dead JPEG, the dead nav/footer CSS,
  and the deleted AI-prompt strings account for nearly all of the drop.
- **Repoint every call** at the real endpoint with a relative, same-origin
  path (the router has no `/api/tools` prefix — `POST /benchmark` etc. are
  the paths the pages already know). Field names have to match the request
  schema exactly (`api/schemas.py` is `extra="forbid"`, snake_case), which
  for benchmark, readiness and valuation meant rebuilding the payload
  rather than just swapping the URL — see each tool's `30-submit.js`/render
  script, or valuation's `App()` in `40-main.js` for the four-endpoint
  case. Buyers is a fresh page, so its `10-main.js` posts the right shape
  from the start (`POST /buyer/apply`, singular — the static page is
  plural `/buyers/`, so unlike the other three tools this was never even a
  near-collision).
- **Emit height.** `shared/height.js` posts `{type: "wusool:height", height}`
  to `parent` on a `ResizeObserver`; every tool's `index.html` includes it
  as its last script. `embed.js` disambiguates which iframe a message came
  from via `event.source === iframe.contentWindow`, not a shared id — the
  child has no way to learn an id the parent assigns after creating the
  iframe, so an earlier draft that required one silently never matched and
  every embed stayed pinned at its placeholder height forever. Caught
  before any tool used it.

  The height is measured from **`document.body`**, never
  `document.documentElement`. `documentElement.scrollHeight` is the
  scrolling element's scroll area, which inside an iframe can never report
  less than the iframe's own viewport — so every tool's first report was
  just the height the iframe already had, the observer never fired again,
  and all four embeds sat pinned there with the rest of the form clipped
  and, under the `scrolling="no"` the loader used to set, unreachable.
  `<body>` is a plain auto-height block and measures real content.

  For the same reason `embed.js` carries **no fixed dimensions**: no
  per-tool `fallbackHeight`, no `scrolling` attribute. The pre-handshake
  placeholder is `100vh`, which is right at every screen size, and leaving
  scrolling at the browser default means a late or wrong height degrades
  to an inner scrollbar instead of a dead end. `embed.js` also sets its own
  host container to `height:auto` — Webflow's embed containers shipped a fixed
  `height:100vh` that the grown iframe overflows, putting the bottom of
  every form behind the footer.

Everything under here is served by `ToolStatic`, which sets the CSP
`frame-ancestors` and the two-tier cache policy. `embed.js` is deliberately
short-cached: it is both the cutover switch and the rollback switch.

`embed.js` must use the **trailing-slash directory form** — `/valuation/`,
not `/valuation`. Starlette's `html=True` serves `index.html` for a
directory path (`/valuation/` → 200), but a bare `/valuation` costs a 307
redirect to `/valuation/` first — same headers, one avoidable round trip.
Verified against this repo's pinned Starlette (1.6.0): the redirect
response itself still carries the CSP and cache headers, so nothing breaks
if `embed.js` gets this wrong, it's just slower. Covered by
`tests/unit/test_static_headers.py` so the redirect cost isn't
rediscovered as a production latency mystery.

The mount is wired: `server/main.py` mounts `ToolStatic(directory=static_dir(), html=True)`
at `/`, last, after every router — verified live and via a real `podman build`
image inspection that the wheel actually ships this directory
(`.dockerignore` excludes `**/*.md`, so only the non-`.md` files here reach
the image).

Why this directory and not a top-level one: `_deploy.yml`'s toolkit change
detection matches `^server/`, and `pyproject.toml`'s hatchling
`packages = ["app"]` ships every non-Python file under `app/` into the
wheel — so files here deploy with no CI or Dockerfile change.

## get-started

The second Tally replacement, and the first tool that embeds as a **modal**
rather than inline: the CTA it replaces opens an overlay over the page,
leaving the URL unchanged, so an inline iframe would have meant
redesigning the page around it. The website's side is one snippet —
`<script src=".../embed.js" data-tool="get-started" data-modal
data-trigger='[data-form="get-started"]'>` — pointed at the button that already
exists.

Modal mode in `embed.js` is an early return placed *above* every statement of
the inline path, so a tag without `data-modal` — which is all four of the
original tools — executes exactly what it always has. `wusool:height` stays
wired to the inline path only: a modal is a fixed overlay that scrolls
internally and has no iframe to grow. `test_embed_js.py` pins both, so a
later refactor that pulled the four onto the modal machinery fails rather
than quietly changing their behaviour. The iframe is built on first open, so
a visitor who never clicks the CTA never loads the form.

Its three selects are plain `<select>`s, not the buyers page's click-to-
toggle `.ms` widget: every one is single-select with at most nine options,
which is what a native control is for. `test_static_contract.py` pins
`#sector` to `GET_STARTED_SECTORS` and `#sellTimeline` to
`SELL_TIMELINE_OPTIONS`; `#geography` is deliberately unpinned, since it
writes to free-text `organizations.hq_country` and has no option set to
drift against. Picking `Other` reveals a free-text box, which the endpoint
folds into `organizations.description` — `Other` on its own maps to
Diversified / Generalist and tells the seller team nothing.

Revenue and EBITDA are entered in **AED**, the label the live Tally form
uses, and divided by the pegged 3.6725 before posting — the same conversion
`benchmark/30-helpers.js`'s `toCalc` already does. Every destination
downstream is USD and nothing server-side converts.

## report

One page serves every gated insights report. `embed.js` passes the report as
`?slug=`, taken from `data-report` on the website's report page
(`src/pages/reports/[slug].astro` in wusool-website). It only
does so after checking the slug against the shape the server accepts, so the
iframe path still comes only from `TOOLS`. The iframe starts at height 0
rather than 100vh, so a page without a report takes no space.

`10-main.js` fetches `GET /reports/<slug>` and renders whatever HTML comes
back, either the 25% preview or the whole report, into `#report`. It shows
the gate when `locked` is true. On unlock it re-renders with the whole
report rather than appending the rest. That restores any wrapper element the
preview cut left open, and the reader keeps their place.

Reports reach this page already flattened (`providers/chromium/renderer.py`),
so every report is static HTML here. Fixed-width exports, such as 794 px A4
pages, are scaled with a CSS `transform` to fill the frame (`fit()` in
`10-main.js`), up on desktop and down on a phone. Not CSS `zoom`: iOS Safari
mis-sizes images under it. The live report frame scales the same way, up and down
(`shared/interactive.js`), so the page keeps its size when the live copy replaces the static one.
Reflowing HTML stays at 1:1. Both also pin any
`height: 100%` image that came out a different height from its box
(`pinImages`): Safari ignores that height on some full-page covers. On a phone, fixed pages mean pinch-to-zoom reading, a limit of
fixed-page documents.

While locked, `#gate` overlays the end of the preview: the last stretch is
blurred behind the "Keep reading" card, and the page ends at the card. The
preview ends where the editor set it: after the free pages of a paged export,
after the first block of one without pages, or at the locked share of a rich
text report. That block carries `data-wusool-gate`, and the server cuts
there.

The report's own `<style>` applies to the whole iframe document. The gate's
rules are therefore all scoped under `#gate`. Nothing in a report can run
code here: the renderer strips `<script>`, inline `on*` handlers,
`javascript:` URLs, iframes, objects, `<base>` and meta refreshes before
saving. `test_report_renderer.py` pins this, and CI fails if it can't run.

## shared/interactive.js

Loads an exported bundle from the Sanity CDN into a sandboxed frame:
`sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox"`, no
`allow-same-origin`. `WusoolInteractive.mount(container, url, exhibit)` fetches
the file once per URL and sets it as `srcdoc`, with a small script injected
before `</head>` (never ahead of the doctype, which would force quirks mode).

With an `exhibit` id (`<section id>#<figure number>`), that script hides
everything but that figure, strips its ancestors' padding, and keeps polling,
because the bundle swaps its page in after load. Without one, it reports the
whole page's height. The frame's origin is `"null"`, so the parent matches
messages by `event.source`, never by origin. The frame fires a `ready` event
when the bundle first draws.

The report page mounts the whole bundle after an unlock when the response has
`interactive_url`, and hides the static copy once the frame is ready. If the
load fails, the copy stays. A frame is collapsed until it draws and removed after
30 s without a first paint, so a bundle that never draws leaves no gap.

## shared/submission-id.js

One id per page load, for every tool. It must not be generated inside a
submit handler: `tool_runs_repository.start()` tells a retry apart from a
returning visitor by comparing `payload.submission_id` against the colliding
row's, so a per-click id makes a network retry look like a second visit and
returns a 409 to someone who never got through. Buyers and readiness
re-enable their submit button on failure and so could actually hit it;
benchmark and valuation swallow the failure and carry on, so for them this
is a no-op today, included so one invariant covers every page.
`test_static_contract.py::test_no_page_mints_its_own_submission_id` pins
that no page calls `crypto.randomUUID` itself.

## shared/analytics.js

Consent-gated PostHog tracking for every tool page. It stays off, with no
network call, until the visitor has accepted tracking. Direct visits and dev
read `localStorage["wusool_analytics_consent"]` on this origin; embedded pages
get the choice from `embed.js`, which relays the website's banner. If the parent
has not answered after 3 seconds, the visitor counts as not consenting.

**Consent contract for the website banner.** On the website origin, either set
`localStorage["wusool_analytics_consent"]` to `"granted"` or `"denied"`, or call
`WusoolAnalytics.setConsent(true | false)`, which `embed.js` defines. Either one
reaches every embedded tool, including the Get Started modal, and a later
change (a withdrawn choice, or another tab) is relayed too. Withdrawing
opts the visitor out and clears the remembered UTM tags.

Call `setConsent` from the banner's buttons. It also fires an anonymous pixel
(`GET /analytics/consent?choice=...`) that counts the click as `consent_choice`
without an id or a cookie. Writing `localStorage` alone works, but isn't counted.

**Events.** Properties come only from an allowlist (`tool`, `step`, `language`,
`source`, `submission_id`). Anything else is dropped before sending, and the
script has no code that reads a form field.

| Event | When | Properties |
|---|---|---|
| `tool_opened` | The page loads | `tool`, `language`, `submission_id` |
| `tool_started` | First input, change or click on a form control | same |
| `tool_step_completed` | A page calls `WusoolAnalytics.step(name)` for the step just finished (once per step per load): readiness sections, benchmark steps, valuation gate and results | plus `step` |
| `tool_completed` | A lead submit returns 2xx | plus the last `step` |
| `tool_abandoned` | The page closes after a start and before completing (sent by beacon) | plus the last `step` |
| `book_call_clicked` | A click on a `calendar.app.google` link in the page | plus `source: "tool"` |
| `$pageview`, `$pageleave` | The page loads, and closes, on a direct visit only; an embedded tool is counted by the page it is embedded in (PostHog's own events, for Web analytics and time on page) | PostHog's page properties, plus `is_test` |

`embed.js` also sends `cta_clicked` with the `data-form` name (letters, digits and dashes, up to 40) when a visitor who chose Accept all clicks a website button marked `data-form`. It never sends the button's text.

`embed.js` does the same for the website's pages (`trackPages`): after Accept all it
loads PostHog on the page with page views and page leaves on, and replay and
autocapture off. Withdrawing consent opts the visitor out.

The script also wraps `fetch` for the lead submit routes (`SUBMIT_PATHS`, kept in
step with the server by `test_static_contract.py`) and the report unlock. It adds
an `analytics` object to the JSON body: `visitor_id` and `consent` (false and null
when tracking was not accepted) and the visit's first-touch `utm` tags. The UTM tags
go to our own server, so they are sent even without consent; remembering them
across visits needs consent.

Autocapture is off. Session replay runs only after the visitor accepts tracking,
and only if the PostHog project has "Record user sessions" switched on. The
recording shows the page as the visitor saw it, including the results and the
company and revenue they typed. Name, email, phone and LinkedIn fields, and the two
places that echo them as text (`#code-email`, `#resDate`), are drawn as blocked
boxes by `REPLAY_BLOCK` in `analytics.js`; `test_static_contract.py` fails if an
email, phone or LinkedIn input is left out. Network bodies, headers and console
output are never recorded. To hide another field, add it to `REPLAY_BLOCK` and
bump the `analytics.js?v=` tag on every tool page.
