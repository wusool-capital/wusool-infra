# Reference: what Sanity stores and the site renders

Source of truth: `studio/schemas/*.ts` in `wusool-website` (the Studio) and
`server/app/modules/lead_magnets/` in `wusool-infra` (the report page and PDF). If a check here disagrees with the live schema (the Sanity connector's
**get schema** tool), trust the schema and tell the person.

Project `qjvm6ww8` (Wusool Website), dataset `production`, Studio
`https://www.sanity.io/@omfvvvyd1/studio/sifkoluqlhl4r47fuk464jpj/wusool`.

## Tools

Claude chat (or Cowork) with the **Sanity connector** and the **code tool** turned on.
In Claude Code, the code tool is the shell.

| Job | Tool |
|---|---|
| Read | Sanity **query documents**. Responses cap near 64 KB: project only the fields you need, and use `length(field)` for large text |
| Write fields | Sanity **create documents** / **patch documents**. Each call must be under 100 KB of JSON. Both save drafts only |
| Files: featured image, body images, report HTML | Sanity **upload from file**, then a POST from the code tool |
| Publish | Sanity **publish documents**, only with the person's approval (see Publish) |
| Checks on an attached file | The code tool (shell or Python). Never paste a large file into the conversation |

Never delete or unpublish anything.

### Upload a file

One upload per file; the file never goes into the conversation.

1. Call **upload from file**: `projectId: qjvm6ww8`, `dataset: production`, `assetType`
   `image` (featured image, body images) or `file` (report HTML), and the `filename`.
2. In the code tool, POST the file's raw bytes to the returned `uploadUrl`, with its
   `Content-Type` and no auth header, JSON, base64 or multipart wrapping:

   ```python
   import urllib.request
   req = urllib.request.Request(UPLOAD_URL, data=open(PATH, "rb").read(), method="POST",
                                headers={"Content-Type": "text/html"})
   print(urllib.request.urlopen(req).read().decode())
   ```

3. The response's `reference` is the field value, as is: `featuredImage`, a rich-text image
   block (add `_key` and `alt`), or the `htmlFile` of a report or article.
4. A `403` saying `blocked-by-allowlist` or `Host not in allowlist` means the code tool
   can't reach Sanity. Tell the person uploads are blocked: a Claude org owner must add `mcp.sanity.io` under
   **Organization settings → Capabilities → Code execution → Additional allowed domains**,
   then start a new chat. An upload URL expires; prepare a new one if it did.

### Create a draft

1. Call **create documents** with the `type` and every field inside `content`. Leave out
   `_id`: Sanity generates it. Note the returned `drafts.<id>`.
2. If the JSON nears 100 KB (a long rich-text body), create without `body`, then
   **patch documents** on the draft: `setIfMissing: {"body": []}`, then
   `insert: {after: "body[-1]", items: [...]}` in batches under 90 KB.
3. Later changes in the same run: **patch documents** on the draft id (`set`, `unset`).

### Publish

Only when the person approves this document, every time:

1. Show them: title and live URL (`wusoolcapital.com/reports/<slug>` or
   `wusoolcapital.com/insights/<slug>`), and, if `bannerPinned` or `featured` is true,
   which item it unpins (query the currently pinned one).
2. Publish only after they reply "publish" or clearly approve. Approval covers this one
   document; a later edit needs a new approval.
3. Call Sanity **publish documents** with `ids: [{"id": "<uuid>"}]`: the
   id without `drafts.`. It publishes that document's current draft.
4. Confirm it went live, as the sub-skill describes.

### Fields to set yourself

The Studio's `initialValue`s don't apply. Always set these yourself:

  | Type | Field | Value |
  |---|---|---|
  | report | `bodyFormat` | `"rich"` or `"html"`. Unset reads as HTML on the server. Never set on insights |
  | both | `publishedAt` | The person's date, else the current time in UTC, as ISO 8601, from the code tool (`date -u +%Y-%m-%dT%H:%M:%SZ`). Never a fixed or example time |
  | report | `bannerPinned` | `false`, unless the person asks to pin it |
  | insights | `contentType` | `"Article"` unless told otherwise |
  | insights | `featured` | `false`, unless the person asks to pin it |

- Never write `renderedHtml`, `renderedPreviewEnd` or `renderedFrom`; the server owns them.
- Never touch report `6ea065ae-fae1-4c7e-a3ec-6d67304ccc17` or its draft.

## Staff fields

The **content** comes from what the person gives: the attached HTML, document, Markdown
or pasted text (`body` / `htmlFile`, plus `keyTakeaways` and `faq` if the
source has those sections). **Every other field is a staff field.**

Rules for staff fields:

- Ask for all of them in one message, as one table with three columns: field (Studio
  label), your suggestion, and what blank means (a few words, from the tables below).
  No other explanation.
- You may suggest a value from the content (marked "suggested"), but only the person's
  answer or an explicit "use your suggestions" fills a field. Never invent a value.
- Under the table, one line: "Still blank: X, Y, Z. Leave these blank?" Wait for an
  explicit OK. Required ones can't be left blank.
- After writing, end with one line listing the fields left blank.

Reports with an HTML file also have **Keep it interactive** (no, if left blank: readers get
the flat copy after the form). Ask it as `reports.md` describes.

### Insights staff fields (Studio order)

| Field | Required | If left blank |
|---|---|---|
| Title | Yes | — |
| Slug | Yes | — (suggest from the title) |
| Content type | Yes | — (Article, Playbook, Case Study, Press or Report) |
| Excerpt | Yes | — (the /insights card and search results) |
| H1 | Yes | — (the page heading; suggest the title) |
| SEO title | Yes | — (30 to 60 characters) |
| SEO description | Yes | — (70 to 160 characters) |
| Featured image | No | The card has no picture |
| Hero image | No | The page has no hero picture |
| Author | No | No author on the article |
| Primary silo | No | No silo tag |
| Published date | No | Now |
| Featured (pin to top of /insights) | No | Not pinned |
| OG title (share title) | No | The title |
| Target keyword | No | None |
| End-of-page button (text + link) | No | The page's default button |
| Press outlet and Press URL (Press only) | No | None shown |
| Insight + report? | Ask always | Not linked to a report |

### Reports staff fields (Studio order)

| Field | Required | If left blank |
|---|---|---|
| Title | Yes | — |
| Slug | Yes | — (suggest from the title) |
| Excerpt | Yes | — (the /reports card and search results) |
| SEO title | Yes | — (30 to 60 characters) |
| SEO description | Yes | — (70 to 160 characters) |
| OG title (share title) | No | The title |
| Free pages (HTML) / Locked share % (rich) | No | 1 page / 75% locked |
| Featured image | No | The card has no picture |
| OG image (share picture) | No | The featured image |
| Primary silo | No | No silo tag |
| What's inside (short bullets) | No | None shown |
| Reading time | No | None shown |
| Published date | No | Now |
| Pin to banner | No | Not pinned |
| Banner button text | No | "Get the report" |
| End-of-page button (CTA text + CTA URL) | No | No button |

## Fields

### `report`

| Field | Type | Rule |
|---|---|---|
| `title` | string | Required |
| `slug` | `{_type:"slug", current}` | Required, `^[a-z0-9-]+$`, unique among reports |
| `excerpt` | text | Required, 2–3 sentences. The site's build fails without it |
| `seoTitle` | string | Required, 30–60 characters. The build fails without it |
| `seoDescription` | text | Required, 70–160 characters. The build fails without it |
| `ogTitle` | string | Optional |
| `ogImage` | image | Optional, uploaded |
| `bodyFormat` | `"rich"` \| `"html"` | Always set |
| `body` | rich text | Required when `rich`. Plain paragraphs only: style `normal`, bullet and numbered lists, `strong`, `em`, `underline`, `strike-through`, `code` and links. No headings, no images: turn a heading into a bold paragraph |
| `htmlFile` | file | The exported page as an uploaded `.html` file. Use this for HTML reports |
| `html` | text | The same page pasted as text. Exactly one of `html` and `htmlFile`; leave `html` unset |
| `interactive` | boolean | HTML only, needs `htmlFile`. `true` gives unlocked readers the live report; the free preview stays flat. Blank = flat |
| `freePages` | integer ≥ 1 | HTML only. Blank = 1; the last page always stays locked |
| `lockedPercent` | integer 10–90 | Rich only. Blank = 75 |
| `featuredImage` | image | Uploaded (see Upload a file), with `alt` |
| `silo` | enum | See below |
| `inside` | array of strings | Short bullets shown on the report page |
| `readingTime` | string | Optional, such as `"12 min"` |
| `publishedAt` | datetime | Always set |
| `bannerPinned` | boolean | Pinning moves the home banner from the current report |
| `bannerCtaText` | string ≤ 30 | Banner link wording. Blank = "Get the report"; the site adds the arrow |
| `ctaText`, `ctaUrl` | string | Both or neither. `ctaUrl` is a full address or a site path like `/sell` |
| `companionInsight` | reference to `insights` | Only when the person asks, and only to a published insight |
| `gateId`, `featured`, `lastUpdated` | | Leave unset |
| `preview` | image | Never set: a developer script makes it |
| `renderedHtml`, `renderedPreviewEnd`, `renderedFrom`, `renderedPdf` | | Never set: the tools server writes them |

### `insights`

| Field | Type | Rule |
|---|---|---|
| `title` | string | Required |
| `slug` | `{_type:"slug", current}` | Required, `^[a-z0-9-]+$`, unique among insights |
| `contentType` | enum | Required: `Article`, `Playbook`, `Case Study`, `Press`, `Report` |
| `excerpt` | text | Required, 2–3 sentences |
| `body` | rich text | Required. See **Rich text** |
| `keyTakeaways` | array of strings | Optional, one string per takeaway |
| `faq` | array of `faqItem` | Optional. Each item: `{_type:"faqItem", _key, question, answer}`; both required, plain text |
| `ctaText`, `ctaUrl` | string | Both or neither |
| `featuredImage`, `heroImage` | image | Uploaded (see Upload a file), with `alt` |
| `author` | reference to `teamMember` | `{_type:"reference", _ref:"<id>"}`. Look the people up: `*[_type == "teamMember"]{_id, name}` (published) and offer their names, never ids |
| `silo` | enum | See below |
| `publishedAt` | datetime | Always set |
| `featured` | boolean | Pins to the top of /insights, unpinning the current one |
| `h1` | string | Required. The build fails without it |
| `seoTitle` | string | Required, 30–60 characters. The build fails without it |
| `seoDescription` | text | Required, 70–160 characters. The build fails without it |
| `ogTitle` | string | Optional |
| `ogImage` | image | Optional |
| `targetKeyword` | string | Optional |
| `pressOutlet`, `pressUrl` | string, url | Press only |
| `gated`, `hideFromListings`, `lastUpdated`, `readingTime`, `wordCount` | | Leave unset unless the person asks |
| `bodyFormat`, `hideHeader`, `htmlFile` | | Never set: the site does not read them for insights |

### `silo` values (exact spelling)

`Sell Your Business`, `Business Valuation`, `Exit Strategy`, `Buy a Business`,
`GCC M&A Market`, `General`, `Entrepreneurship Through Acquisition (ETA) GCC`.

## Decode an exported bundle

Design-tool exports are self-unpacking: the page sits inside `__bundler/template` and
`__bundler/manifest`, so grepping the raw file misses most of it (it reports "no page
viewer" for a report that has one). Run this in the code tool first; it writes the
readable text to `decoded.html` and prints nothing else. A plain HTML file with no bundle
is copied as it is.

```python
import base64, gzip, json, re, sys

html = open(sys.argv[1], encoding="utf-8").read()


def block(kind):
    found = re.search(rf'<script type="__bundler/{kind}">(.*?)</script>', html, re.S)
    return found.group(1) if found else None


template = block("template")
if template is None:
    text = html
else:
    parts = [json.loads(template)]
    for item in json.loads(block("manifest")).values():
        if "javascript" in item["mime"] or item["mime"].startswith("text/"):
            raw = base64.b64decode(item["data"])
            parts.append((gzip.decompress(raw) if item.get("compressed") else raw).decode("utf-8", "replace"))
    text = "\n".join(parts)
open("decoded.html", "w", encoding="utf-8").write(text)
```

Run the checks on `decoded.html`. Only the size check uses the original file.

## Rich text (Portable Text)

**Insight `body`.** Allowed, and nothing else:

- **Styles:** `normal`, `h2`, `h3`, `h4`, `blockquote`. No `h1`. Headings start at `h2` and
  never skip a level.
- **Lists:** `listItem: "bullet"` or `"number"`, with `level` (1 = top).
- **Decorators:** `strong`, `em`, `underline`, `strike-through`, `code`.
- **Annotation:** `link` with `href` (full URL, site path, or `mailto:`).
- **Image block:** `{_type:"image", _key, asset:{_type:"reference", _ref:"image-…"}, alt}`.
  Ask the person to attach each image, upload it, and always set `alt`.
- **Table block:** `{_type:"table", _key, title, headerRow, rows:[{_type:"row", _key,
  cells:["…","…"]}]}`. Use it for a table in the source; cells are plain text.
- **Other blocks:** `stat` `{value, label}`, `quote` `{text, attribution}`, `cta`
  `{text, url}`, `reportDownload` `{report: {_type:"reference", _ref:"<published report id>"}}`
  and `faqBlock` `{faq:[faqItem]}`. Use them only when the person asks for one.
- **Not possible from here:** chart (`exhibit`) blocks, embeds, iframes, code blocks,
  colours, fonts. A chart needs a developer's conversion script; say so in `checks.md`
  and keep the chart's data as a table or a sentence.

**Report `body`** (rich reports) is narrower: `normal` paragraphs, bullet and numbered
lists, the decorators above and `link`. No headings, no images, no blocks.

Every array item needs a unique `_key` (8–12 random lowercase letters and digits).
Shape:

```json
{"_type":"block","_key":"a1b2c3d4","style":"normal","markDefs":[
  {"_type":"link","_key":"l1k2e3y4","href":"/reports/some-slug"}],
 "children":[
  {"_type":"span","_key":"s1p2a3n4","text":"Read the ","marks":[]},
  {"_type":"span","_key":"s5p6a7n8","text":"full report","marks":["l1k2e3y4","strong"]}]}
```

A list item is the same block plus `"listItem":"bullet","level":1`.

## Report HTML (the `html` field)

The server opens the HTML in a locked-down headless Chromium, waits for it to settle,
then saves a static snapshot:

- **No network while rendering.** Scripts, images and data must be inline. External
  stylesheets stay as `<link>` for readers' browsers, but the PDF download loads only
  `fonts.googleapis.com`, `fonts.gstatic.com` and `cdn.sanity.io`.
- **`<meta http-equiv="refresh">` is stripped**: the page must not depend on it.
- **Scripts, iframes, embeds and event handlers are removed** from the snapshot, so
  anything visible must be drawn by the time the page settles (8 s max, 30 s overall).
- **Free pages:** `freePages` only works when the page has a page viewer: an element
  with a shadow root and more than one child (each child is a page). Without one, the
  form gate falls at the first block, whatever `freePages` says.
- `<template>`, `<noscript>` and `[hidden]` content is removed.

## Brand (advisory, never blocking)

From `server/app/modules/lead_magnets/static/*/00-styles.css`:

| Token | Value |
|---|---|
| Navy | `#000523` |
| Sky | `#C6E1EE` |
| Paper | `#F7F5F0` |
| Fonts | DM Sans, Inter |

`#336a85` (darkened Gulf Blue) is the docs-diagram accent, not a site colour.

## How the site publishes

- Only **published** documents go live; drafts never do.
- A publish starts the website's build and deploy through a Sanity webhook. It takes about
  2 minutes, longer when the full checks run. The page is not live until it finishes.
- The build stops for every page if a published document lacks its SEO title, SEO
  description, H1 (insights) or excerpt (reports). A Slack alert names the document.
  Never publish one of those without them.
- A report's page and PDF come from the tools server, which renders each report after it is
  published (`renderedHtml`, `renderedPdf`).
- Pinning a report to the banner, or an insight to the top of /insights, unticks the
  other one. The site does this itself; the newest publish wins.
- Clearing a field here clears it on the site.

## Studio link (optional)

For a person who wants to look before publishing, give the Studio address:
`https://www.sanity.io/@omfvvvyd1/studio/sifkoluqlhl4r47fuk464jpj/wusool`. They find the
document by its title.
