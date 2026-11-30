# Insights flow

Use `reference.md` for every field rule and for how to upload, create and publish.

## 1. Format

Every insight is rich text: convert the input to Portable Text. In the code tool, save the
input as `source.md` (or `source.html`).

If the input is an exported page with its own design, or has live charts, say so plainly:
"The site can't show an exported page or live charts from here. I can publish the text as a
standard article. Charts need a developer." Continue only if they agree.

Then follow `blog-worthiness.md`. Continue only on a **Publish** verdict, or when the
person chooses to go ahead anyway.

## 2. Check the content

Convert to Portable Text as `reference.md` describes.
- Allowed styles, lists, marks and links only; every item gets a `_key`.
- `h1` becomes the `title` (or `h2`). Headings start at `h2` and never skip a level.
  A table in the source becomes a `table` block.
- Ask for each image file and where it goes; upload it as `reference.md` describes.
- If the input has a key-takeaways or FAQ section, move it into `keyTakeaways` / `faq`
  instead of the body. Both are optional.

## 3. Fields

Ask for the insights **staff fields** in `reference.md`, as that section describes.
Limits: `seoTitle` 30 to 60 characters, `seoDescription` 70 to 160. H1, SEO title and SEO
description are required: the site's build stops without them. For the author, look up the
team members (`reference.md`) and offer their names; leave it blank rather than guess. `silo`
takes only the listed values.

## 4. Slug

Sanity, which also counts drafts:

```groq
count(*[_type == "insights" && slug.current == $slug])
```

Must be `0`. If it's taken, propose another web address in one line.

## 5. Insight + report

When the person said yes to "Does this article promote a report?":

1. Check the report is **published**, using the `published` perspective:

   ```groq
   *[_type == "report" && slug.current == $reportSlug][0]{_id, title}
   ```

   If it returns nothing, check for a draft (raw perspective). If only a draft exists,
   tell the person to publish the report first, or the link won't work. Stop until they
   confirm.
2. Set `ctaText: "Download the full report"` and `ctaUrl: "/reports/<reportSlug>"`.
3. Add one inline link to `/reports/<reportSlug>` in the body, where the article first
   mentions the report (a `link` markDef). Show the person the sentence.
4. After the insight is published, offer to set the report's **Companion Insight** to it,
   so the insight page shows a "Download the report" box. That edits a published report:
   it needs its own approval and a new publish.

## 6. Confirm

One message, before writing: any check that failed (passed ones in one line), the
staff-field table, and "Still blank: … Leave these blank?". Wait for an OK.

## 7. Write the draft

Upload the featured image (if given) and any images, then create the draft as `reference.md`
describes. Always include `contentType`, `publishedAt` and `featured`.

## 8. Publish (with approval)

Follow **Publish** in `reference.md`. The page appears once the site's update finishes,
about 2 minutes after publishing. Give the person the live URL:
`https://www.wusoolcapital.com/insights/<slug>`.
