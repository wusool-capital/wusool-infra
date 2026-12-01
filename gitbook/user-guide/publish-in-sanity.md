# Publish reports and articles in Sanity

Gated reports and Insights articles are written in the Wusool Capital Studio of the Wusool Website
Sanity project. The SEO title (30 to 60 characters) and SEO description (70 to 160) are
required. A report also needs an excerpt, and an article needs an H1.

After you publish, a report can take up to 10 minutes to be fully processed and uploaded. An
article or a smaller change takes under 5 minutes.

## Publish a gated report

1. Create a **Report**. Fill in the title, slug and excerpt.
2. In the **Tools app** tab, upload the exported report as **HTML bundle**, or write it in
   **Body**. Set **Body Format** to `html` or `rich` to match. An HTML bundle can be at most
   20 MB. A larger file shows "HTML bundle is … MB, the most is 20 MB", and **Publish** stays
   off until you upload a smaller one. Export it again with smaller images.
3. For an HTML bundle, **Free Pages** is how many pages readers see before the form (1 if
   blank; the last page always stays locked). A written report is 75% locked.
4. Optionally tick **Interactive**. After the form, readers get the live report, with its charts
   and clicks. The free preview and the PDF stay flat.
5. Optionally fill in the featured image, primary silo, published date, What's inside, and the
   CTA text and URL for a button after the report. The **SEO** tab sets the share title and image.
6. Optionally tick **Pin to banner** to show the report in the home page bar. It replaces the
   report pinned now.
7. Publish.

**Expected result:** the report's page, gated copy and PDF are ready at
`wusoolcapital.com/reports/<slug>` within 10 minutes. See
[Website lead tools](lead-tools.md#read-a-gated-report) for what readers see.

## Change or remove a report

- **Edit and publish again** to update the live page. Layout improvements to the report page
  reach a published report only once it is published again.
- **Changing the slug** moves the report to the new URL, and the old URL stops working.
- **Unpublishing** removes it from `/reports`.

## Publish an Insights article

1. Create an **Insight**. Fill in the title, slug, content type and excerpt.
2. Write the **Body** in the rich text editor. Optionally add key takeaways and an FAQ.
3. In the **SEO** tab, fill in the H1, SEO title and SEO description.
4. Optionally add the featured and hero images, author, primary silo, published date, and a CTA
   text and URL.
5. Optionally tick **Featured** to pin it to the top of `/insights`. It replaces the pinned one.
6. Publish.

**Expected result:** the article appears on `wusoolcapital.com/insights` within 5 minutes.
Articles are not gated.

## Publish with Claude

Reports and Insights articles, straight from a Claude chat. No Sanity Studio
needed.

### One-time setup for the organization owner

Done once, for everyone in the Claude organization.

1. In **Settings → Connectors**, add the custom connector
   `https://mcp.sanity.io`.
2. In **Organization settings → Capabilities → Code execution**, turn on
   **Code execution and file creation** for everyone, with network egress on.
3. In the same place, under **Additional allowed domains**, add
   `d2f79t30q3y6bu.cloudfront.net` and `mcp.sanity.io`. The first lets the
   skill load its latest instructions; the second lets it upload files.

### One-time setup for each person (about 5 minutes)

1. Make sure you have a **Sanity account** in the **Wusool Website**
   project. If you don't, ask the tech team (tech@wusoolcapital.com).
2. In Claude, open **Settings → Connectors**, connect **Sanity** and sign in
   with that account. If Sanity asks for an organization, choose the one
   with the Wusool Website project, not the old one.
3. Save the **wusool-content-loader.zip** file you were sent. In Claude, open
   **Customize → Skills** and remove any older **wusool-content** skill.
   Upload the zip as it is (don't unzip it), and turn **wusool-content** on. You only
   do this once: the skill loads its latest instructions itself, so you won't
   be sent a new zip when it changes.

### Publish a report or an article

1. Start a **new chat**.
2. Attach your file (Word, Markdown or the exported report HTML) or paste the
   text. Then type **"Publish this insight"** or **"Publish this report"**.
3. Answer Claude's questions. For an article, Claude first tells you whether
   it's worth publishing.
4. Fill in the details Claude lists: title, excerpt, SEO title and so on. For
   anything you leave blank, Claude tells you what happens.
5. Check the draft, then reply **"publish"**. **Nothing goes live until you
   do.**

**Expected result:** the page is live at `wusoolcapital.com/reports/<slug>`
within 10 minutes, or at `wusoolcapital.com/insights/<slug>` within 5.

### Good to know

- Claude confirms when the page is live and gives you the link.
- If Claude says an upload was **blocked**, start a new chat. If it happens
  again, tell the tech team.
- If Claude says it **couldn't load the latest instructions**, tell the tech
  team.

{% hint style="info" %}
**For the tech team:** `d2f79t30q3y6bu.cloudfront.net` is the `skills-feed`
stack's `distribution_domain_name`. Skill changes reach staff when they are
promoted to `prod`. See
[Update the Claude skill](../technical-documentation/skills-feed.md).
{% endhint %}
