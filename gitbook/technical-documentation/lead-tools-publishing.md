# Report publishing from Sanity

## What it does

Editors write gated reports and Insights articles in the Wusool Capital Studio. It belongs to
the **Wusool Website** Sanity project (`qjvm6ww8`, dataset `production`). The Studio's source
is `studio/` in the website repository.

The website reads Sanity directly, so it builds the `/reports` and `/insights` pages itself.
The Toolkit has one job: it prepares each report's gated page and PDF.

## What happens on a publish

1. The editor publishes in the Studio. Two things start at once.
2. **The website.** A Sanity webhook starts the website's build and deploy. It takes about two
   minutes. A Sanity Function unticks the other banner or featured pin.
3. **The Toolkit.** A second webhook calls the signed **`POST /reports/webhooks/sanity`**. The
   server saves a sync job first, then replies 202 and works in the background. If the save fails,
   Sanity gets an error and retries twice, 30 seconds apart. Signatures older than 10 minutes are
   rejected. Any document type other than a report is ignored.
4. **Render.** Some exported reports draw their pages with JavaScript. The server opens each new
   version once in headless Chromium, with the network blocked, one render at a time, and a
   30-second cap. A report uploaded as an `.html` file is downloaded from Sanity's CDN first.
   Only this dataset's files are fetched, up to 20 MB.
5. **Pictures.** Each embedded picture is uploaded to Sanity as an image and linked by URL,
   because Sanity rejects a save over 4 MB.
6. **Gate.** The cut follows **Free pages**: one by default, and never the last page. A rich
   text report becomes a styled A4 page first and is cut at 75% locked.
7. **PDF.** The server prints the full report once per version and uploads it to Sanity.
8. **Save.** The server saves `renderedHtml`, `renderedPreviewEnd`, `renderedFrom` and
   `renderedPdf` on the report. The webhook filter ignores these writes. Each one still starts
   one more harmless website deploy.
9. **Cache.** The server refreshes its cached copy of the report. A rename or an unpublish
   refreshes the old slug too.

A failed sync is retried. The sweeper runs the sync again within 5 to 10 minutes, with no need
to publish again. A sync gets three attempts in total. After that it is logged as an error and
needs a person to look. A container restart no longer loses a sync. A newer render always wins
over an older one that finishes late.

## What a reader sees

1. `/reports/<slug>` on the website loads `embed.js` from the Toolkit.
2. The Toolkit serves the stored preview. Nothing is rendered per reader.
3. The reader fills in the form and gets an emailed code. The right code returns the whole
   report and sets a cookie.
4. **Download PDF** is a redirect to the stored file. It needs the cookie. It answers 503
   until the PDF exists.

## Order and failures

- A new report's page appears after the website's deploy, about two minutes. Its gated copy
  appears after the Toolkit's render, which can take a minute or two. Until then the report
  page shows nothing to read.
- A missing PDF only affects the download. Publishing again prints it.
- The website's build stops for every page if a published report lacks its SEO title, SEO
  description or excerpt. An Insights article needs an H1 as well.
- The Free plan allows two Sanity webhooks, and the website uses one. Dev has no slot left, so
  test there by running `backfill_report_pdfs.py`.

## Studio fields

The Studio's report type has no `lockedPercent` or `bannerCtaText`. Rich reports lock 75%, and
the banner is the website's. The PDF link is saved in the read-only, hidden `renderedPdf` field.

The Studio refuses an **HTML bundle** (`htmlFile`) over 20 MB and keeps **Publish** off until a
smaller file is uploaded. It matches the Toolkit's own limit (`_HTML_FILE_MAX_BYTES` in
`providers/sanity/report_source.py`), so change both together. Rich text reports, and reports
whose page is in the older `html` field, aren't checked.

## Known gaps

- Sanity's Free-plan dataset is public. This is an accepted risk, described in the Studio's
  README.
- Rendering adds headless Chromium to the server image. A render peaks at about 300 MB of
  memory.
- A published report picks up changes to the report page's layout only when it is published
  again.

## Code

`server/app/modules/lead_magnets`: the `insights_report` folders under `application`, and the
`sanity` and `chromium` providers.
