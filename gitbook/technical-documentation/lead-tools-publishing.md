# Sanity and Webflow publishing

{% hint style="warning" %}
The report tools read the **Wusool Website** Sanity project (`qjvm6ww8`, dataset
`production`), whose Studio lives in the website repository. The Toolkit's
`LEAD_MAGNET_SANITY_PROJECT_ID`, write token and webhook secret must come from that
project, and its webhook filter covers reports only. The report page reads `featuredImage`
and `ctaText` / `ctaUrl`. The Studio has no
`lockedPercent`, `bannerCtaText` or `renderedPdf`, so rich reports lock 75%, the banner says
"Get the report", and the PDF link is saved in `renderedPdf`, which Studio shows as unknown. The Webflow card step below still
runs after the page and PDF are saved.
{% endhint %}

## What it does

Editors write gated reports and Insights articles in the Wusool Reports
Studio (Sanity). Publishing there updates wusoolcapital.com automatically:
reports get a card in Webflow's Reports collection, and articles become
Webflow Insights items.

## How a report publish works

![How a Sanity publish reaches the website](../.gitbook/assets/sanity-publish.svg)

1. Sanity calls the signed **`POST /reports/webhooks/sanity`** webhook. The
   server replies 202 at once and syncs in the background, so Sanity never
   times out and retries. Signatures older than 10 minutes are rejected.
2. **Render.** Some exported reports draw their pages with JavaScript. The
   server opens each new version once in headless Chromium, with the network
   blocked, one render at a time, and a 30-second cap. It saves the drawn
   page and the preview cut back to Sanity. Readers are only ever served this
   stored copy.

   The cut follows the editor's **Free pages** setting: one by
   default, and never the last page. Changing it renders the report again.
   A report uploaded as an `.html` file instead of pasted (`htmlFile`) is
   downloaded from Sanity's CDN first: only this dataset's files, up to 20 MB.
   The saved page has no embedded pictures. Each one is uploaded to Sanity
   as an image and linked by URL, because Sanity rejects a save over 4 MB.
3. **Rich text reports** become a styled A4 page first, cut at the editor's
   **Locked share** (75% by default). Then they follow the same path.
4. **Card.** The server creates or updates the report's card in Webflow's
   Reports collection. Its SEO title, description and share title come from
   the report's SEO tab, or the title and excerpt when blank. Cards go live without a Webflow site publish.

A failed sync is only logged; republishing the report repairs it. A newer
render always wins over an older one that finishes late. The webhook returns
503 until Sanity and Webflow credentials are all configured.

## Pins

Two pins are kept in step between Sanity and Webflow:

- **Pin to home page banner** (reports): the "Just released" bar on the
  home page. Its link wording is the report's **Banner button text**; the
  sync always writes it (blank becomes "Get the report", plus an arrow).
- **Pin to top of /insights** (articles): the featured article.

Taking a pin unticks it everywhere else, in Sanity and Webflow. If two
editors pin at once, the later edit wins. The server never refills an empty
pin: the banner shows nothing, and the `/insights` featured block shows the
newest article. The top of `/reports` isn't pinned; it always shows the
newest report.

## Insights articles

The same webhook carries Insights articles, which aren't gated.

- Bodies, written as rich text or pasted HTML, are sanitized against an
  allow-list. Webflow's API would otherwise store scripts as-is.
- Items the server creates are marked as Sanity-managed. It never updates or
  unpublishes an item without that mark, so a hand-written article with the
  same slug is skipped.
- A Sanity article's **Pin to top of /insights** clears every other pin on
  the site, hand-written articles included.
- Hiding articles stays in Webflow.
- An article can carry an HTML file and chart blocks. The server captures a
  still image of each chart with Chromium and stores it on the article.
  The Webflow page shows the still, and `embed.js` with `data-tool="insight"`
  swaps in the live chart as the reader scrolls to it. The Insights page
  template needs that script added by hand.
- An article written as **HTML file as the whole page** gets a
  `<figure data-page data-bundle>` marker as its Webflow body. Below it goes
  the page's text, read by Chromium. The same `embed.js` script mounts the file in
  a sandboxed frame, a full screen tall under the site header. It hides the
  template's article body once the file has drawn. With **Hide header and
  author details**, the marker is `data-page="bare"` and the whole article
  section goes, title and author row included.
- Links inside a report or article frame open in a new tab. Followed in
  place, they showed a blank page, because the website refuses to load in a
  frame.

## Known gaps

- Sanity's Free-plan dataset is public. This is an accepted risk, described
  in the Studio's README.
- The Studio README notes the webhooks were created disabled and without a
  secret. Check in Sanity that both are enabled and signed.
- Rendering adds headless Chromium to the server image, and a render peaks at
  about 300 MB of memory.
- A published report picks up changes to the report page's layout only when
  it is republished.

## Code

`server/app/modules/lead_magnets`: the `insights_report` and
`insights_article` folders under `application`, and the `sanity`, `webflow`,
and `chromium` providers. The Studio itself is in `sanity/` at the repo root.
