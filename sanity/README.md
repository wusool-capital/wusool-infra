# Wusool Reports Studio

> **Moved.** The report tools now read the **Wusool Website** project (`qjvm6ww8`),
> whose Studio is `studio/` in the website repository. This folder describes the older
> Insights and Reports project (`itidwo8t`). For the new project, set the Toolkit's
> `LEAD_MAGNET_SANITY_PROJECT_ID`, write token and webhook secret from it, create a
> reports-only webhook with the URL, projection and settings below and this filter, and add
> the CORS origins below. The Free plan allows two webhooks and the website already uses one.
>
> `_type == "report" && (delta::operation() != "update" || delta::changedAny((title, slug, bodyFormat, body, html, htmlFile, interactive, excerpt, featuredImage, silo, publishedAt, bannerPinned, bannerCtaText, ctaText, ctaUrl, seoTitle, seoDescription, ogTitle, freePages, lockedPercent)) || !defined(renderedHtml))`

The dashboard where the business publishes gated reports (PRD 3) and
Insights articles. Two document types:

- **Report** (`report`). Publishing one makes it live on
  `wusoolcapital.com/reports/<slug>`: the free part is open, and the rest
  and the PDF download unlock after a name and email form (organisation is
  optional).
- **Insights article** (`insights`). Publishing one creates or updates the
  article at `wusoolcapital.com/insights/<slug>`, written with the rich text
  editor or as pasted HTML.

## How it fits together

1. An editor publishes a report here.
2. Sanity's webhook calls `POST https://tools.wusoolcapital.com/reports/webhooks/sanity`.
3. The toolkit server opens the pasted HTML once in headless Chromium and
   saves what it draws back to the report as static HTML, in the hidden
   `renderedHtml` field (with `renderedPreviewEnd`, where the free part ends). This is how exports that build their pages with
   JavaScript, like "Buyouts in the GCC", become splittable. It also prints the report's
   PDF once, uploads it to Sanity and stores its URL in the hidden `renderedPdf` field;
   the download button redirects to that file. It then creates
   or updates the matching card in the Webflow Reports collection, through
   the live API. This is
   meant to need no Publish in Webflow, which is not yet verified against
   the live site.
4. The Reports template's embed loads `/report/?slug=<slug>` from the
   toolkit server, which reads the HTML from Sanity and gates it.

Server code: `server/app/modules/lead_magnets/` (`api/insights_report/`,
`providers/sanity/`, `providers/webflow/`).

The Studio uses the Wusool Capital logo for its navbar icon (`logo.tsx`)
and favicons (`static/`, which replace Sanity's defaults at build time).
`static/favicon.svg` is the source: keep its path data in step with
`logo.tsx`, and after changing it, regenerate the other favicons from
`static/` with ImageMagick:

```bash
for n in 96 192 512; do magick -density 300 favicon.svg -resize ${n}x${n} -depth 8 -strip favicon-$n.png; done
magick -density 300 favicon.svg -resize 180x180 -depth 8 -strip apple-touch-icon.png
magick -density 300 favicon.svg -define icon:auto-resize=48,32,16 favicon.ico
```

## One-time setup

1. The project is **Insights and Reports** (`itidwo8t`) on the Free plan, with
   a public `production` dataset. The toolkit server reads it without a token.
2. Run the Studio locally, then deploy it:

   ```bash
   npm install
   npx sanity login                          # once per machine
   npm run dev                               # http://localhost:3333
   npx sanity deploy -y                      # https://wusool-reports.sanity.studio (live)
   ```

3. Invite the editors under **Members** in the Sanity project.
4. Two webhooks already exist, **disabled and without a secret**: "Report sync
   (dev)" → `https://63-184-6-136.sslip.io/...` and "Report sync (prod)" →
   `https://tools.wusoolcapital.com/...`. For each environment, once its
   server is deployed: edit the webhook, set a secret (same value as that
   environment's `LEAD_MAGNET_SANITY_WEBHOOK_SECRET`), and enable it. For
   reference, their settings are (the free plan allows 2):

   | Setting | Value |
   |---|---|
   | URL | `https://tools.wusoolcapital.com/reports/webhooks/sanity` (dev: `https://63-184-6-136.sslip.io/reports/webhooks/sanity`) |
   | Dataset | `production` |
   | Trigger on | Create, Update, Delete |
   | Filter | `(_type == "report" && (delta::operation() != "update" \|\| delta::changedAny((title, slug, bodyFormat, body, html, htmlFile, interactive, excerpt, cover, silo, publishedAt, bannerPinned, bannerCtaText, cta, seoTitle, seoDescription, ogTitle, freePages, lockedPercent)) \|\| !defined(renderedHtml))) \|\| (_type == "insights" && (delta::operation() != "update" \|\| delta::changedAny((title, slug, contentType, excerpt, bodyFormat, body, bodyHtml, keyTakeaways, keyTakeawaysHtml, faq, faqHtml, htmlFile, hideHeader, cover, author, silo, publishedAt, featured, h1, seoTitle, seoDescription, ogTitle, targetKeyword, cta))))` |
   | Projection | `{"type": coalesce(after()._type, before()._type), "slug": after().slug.current, "previousSlug": before().slug.current}` |
   | HTTP method | `POST` |
   | Secret | a random string, also stored as `LEAD_MAGNET_SANITY_WEBHOOK_SECRET` |
   | Drafts | off |
   | API version | `v2025-02-19` |

   One webhook per environment serves both types; the server routes each
   event by `type`, and treats a missing `type` as a report. The filter
   lists every field an editor can change, so the server's own saves never start
   a second sync: `renderedHtml` on a report, and `exhibitImages` on an article.
   An article's pin write still passes, because it changes `featured`, and that
   write's own sync is what updates Webflow. Creates and deletes always pass,
   since `delta::changedAny` doesn't match them reliably; an unpublish fires
   as a delete. `!defined(renderedHtml)` catches a report whose rendered copy
   was dropped, for example when an older draft is published over it.

5. Set the server env in the Toolkit Secrets Manager `env` map:
   - `LEAD_MAGNET_SANITY_PROJECT_ID`
   - `LEAD_MAGNET_SANITY_WEBHOOK_SECRET`
   - `LEAD_MAGNET_SANITY_WRITE_TOKEN`, an **Editor** API token (API → Tokens).
     It saves the flattened report back and unticks pins on other documents.
   - `LEAD_MAGNET_WEBFLOW_API_TOKEN`, a Webflow site token with `CMS:read` and `CMS:write`

## Publishing a report

Pick **Write with** first. **Pasted HTML** (the default) keeps an exported
design and its pages: readers see the free pages, then the form. Instead of
pasting, the export can be uploaded as a file in **Report HTML file**; use one
or the other, not both. Claude chat uploads it this way. **Rich text
editor** writes the report in the Studio: it gets a clean page with the title
on top, readers see the unlocked part (the first quarter by default), and the
PDF is printed with page margins.

How much is free is set per report:

- **Free pages** (pasted HTML): how many pages readers see before the form.
  Blank means 1. The last page always stays behind the form, so a number
  larger than the report locks only its last page. An export without pages
  opens its first block.
- **Locked share (%)** (rich text): how much of the report sits behind the
  form, from 10 to 90, measured by text length. Blank means 75. The cut
  never falls inside a list.

Changing either one re-renders the report on the next publish.

Only the title and the report (pasted HTML or rich text) are needed. For the slug, click
**Generate** to build it from the title, or type your own (lowercase letters,
numbers and hyphens). Excerpt, cover image, primary silo, date and the end-of-page
button are optional. The **SEO** tab sets the SEO title, SEO description and
share title; left blank, they use the title and excerpt. The button
needs both its text and its link, and shows below the report. Removing it
here doesn't remove it from the live page; clear it in Webflow as well. Then publish.

**Pin to home page banner** shows the report in the bar at the top of the
home page ("Just released: …"). One report holds it at a time; with none
pinned, the bar is hidden. The top of `/reports` isn't pinned: it always
shows the newest report.

Publishing a pinned report unticks the box on the report that had the pin,
here as well as on the site, so the boxes always show the truth. One
exception: a draft of that older report edited after your pin keeps its
tick, and publishing that draft takes the pin back.

- **Renaming a slug** unpublishes the old card and creates a new one, so
  the old URL stops working.
- **Unpublishing or deleting** a report unpublishes its card.

## Publishing an Insights article

Fill in the title, slug, content type, excerpt and body. Pick **Write with**
first: the rich text editor, pasted HTML, or HTML file as the whole page.
The choice applies to the body, key takeaways and FAQ. Pasted HTML is cleaned
on publish: scripts, styles, tables and anything else Webflow's rich text
can't show are removed.

**HTML file as the whole page** keeps an exported design exactly, sidebar
included. Upload the file as **Charts HTML file**; the body, key takeaways
and FAQ are hidden. On publish the server writes a marker and the page's text
to the Webflow body. The marker is where `embed.js` mounts the file, a full
screen tall under the site header, and the text is what search engines read.
The file scrolls inside its frame, so sticky parts stay put. Its links open in
a new tab. **Hide header and author details** drops the template's title and
author row, so only the site navbar sits above the file.

The Insights template's head code carries a style that keeps the text copy
invisible until the file draws, so readers never see it flash. It shows
anyway after 12 seconds, or at once if the load fails. With the header
hidden, the site navbar is dark while the file sits at its top and turns
translucent once the reader scrolls, as it does over other articles' hero.

The SEO title, SEO description, share title and H1 default to the title and
excerpt when left blank. Cover image, author, silo, date, target keyword and
the end-of-page button are optional. Then publish.

- The article goes live on `/insights` without a Webflow publish.
- A hand-written Webflow article with the same slug is never overwritten.
  The publish is skipped and logged as `insights_article_sync_skipped_unmanaged`.
- **Renaming a slug** or **unpublishing** works as it does for reports.
- Sanity owns these articles: the next publish overwrites any edit made to
  them in Webflow.
- Clearing an optional field here (key takeaways, FAQ, cover, author, silo,
  SEO fields, button) doesn't clear it on the site. Clear it in Webflow too.
- Key takeaways and FAQ get a "Key Takeaways" / "FAQ" heading, as on
  hand-written articles, unless they already start with a Heading 2.

### Pinning an article

**Pin to top of /insights** (Publishing tab) makes the article the one card
in the featured block. One article holds the pin at a time:

- Publishing a pinned article unpins every other article on the site,
  hand-written ones included, and unticks the box on other Sanity articles.
  As with the report banner, the later of two pins wins.
- Unticking, unpublishing or deleting the pinned article leaves nothing
  pinned. The featured block then shows the newest article by its own sort,
  as `/reports` does. No earlier pin comes back.
- Pinning a hand-written article in Webflow still works until a Sanity
  article takes the pin.

## Interactive reports and charts

An HTML export keeps its charts and clicks. The file stays a Sanity file
asset. After the form, the reader's browser fetches it from `cdn.sanity.io`
and runs it in a sandboxed frame with no access to the page. Opening the
CDN URL directly runs nothing, because the CDN serves HTML with
`script-src 'none'`. Fetching it works because the CDN honours the
project's CORS origins.

- **Report.** Tick **Keep it interactive** next to the HTML file. The free
  preview stays flat. The PDF always prints the flat copy.
- **Article.** Upload the file as **Charts HTML file**, then add a **Chart
  from the HTML file** block where each chart goes. The server captures a
  still image of each chart at sync and keeps it in the hidden
  `exhibitImages` field. The still image shows first and turns live as the
  reader scrolls to it.
- **Pictures.** A rendered report stores its pictures as Sanity images,
  not inside the page. Sanity rejects a save over 4 MB, and the padel
  report's pictures alone are about 19 MB.

Deploy in this order: first the webhook filter above, in both dev and prod, then
the server. A server that saves `exhibitImages` before the filter is updated
starts a second sync while the first is still writing, and a new article can
get two Webflow items.

CORS origins (Sanity manage → API → CORS origins), credentials **off**:

| Origin | Why |
|---|---|
| `https://www.wusoolcapital.com` | Insight pages on the website |
| `https://wusoolcapital.com` | The same pages without `www` |
| `https://tools.wusoolcapital.com` | The report page, which runs in a frame on the website |
| `https://63-184-6-136.sslip.io` | The same report page on dev |
| `http://localhost:3333` | The Studio (already listed) |

## Accepted risk

On the Free plan the dataset is public. The project ID ships in this
Studio's public bundle, so a technical person could read full reports
without the form. The CORS origins above add no new exposure: the files were
already public. A private dataset (Growth plan) plus a read token in
`providers/sanity/report_source.py` closes this. Nothing else changes.
