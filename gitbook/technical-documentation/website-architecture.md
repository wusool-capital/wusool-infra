# Wusool website architecture

The website at `www.wusoolcapital.com` is the core of the public-facing platform. It is a static
Astro site on Cloudflare Workers, built from Sanity content. Lead tools and gated reports come
from the Wusool Toolkit. Content is written in Sanity Studio, or from Claude with the
`wusool-content` skill.

![Wusool website architecture](../.gitbook/assets/website-architecture.svg)

## How the pieces connect

- **Publish.** An editor publishes in Sanity Studio, or Claude publishes through the Sanity MCP.
  A Sanity webhook starts the website's GitHub Actions run. It reads the published content,
  builds the site, and deploys it to Cloudflare in under 5 minutes.
- **Lead tools and reports.** Every page loads `embed.js` from the Toolkit. It opens the lead
  tools and the gated report reader, which the Toolkit serves.
- **Report rendering.** A second Sanity webhook tells the Toolkit about a report publish. The
  Toolkit renders the report, prints its PDF, and writes both back to Sanity. See
  [Sanity publishing](lead-tools-publishing.md).
- **Claude skill.** The `wusool-content` skill loads its instructions from the skills feed on
  every run, then writes drafts to Sanity through the Sanity MCP. See
  [Update the Claude skill](skills-feed.md).

The Wusool MCP is a separate connector. It gives Claude the CRM data on the Toolkit and never
touches the website.

## Resources

| Resource | Link | Used for |
| --- | --- | --- |
| Website | [www.wusoolcapital.com](https://www.wusoolcapital.com) | The live site, a Cloudflare Worker named `wusool-website` |
| Website repository | [wusool-capital/wusool-website](https://github.com/wusool-capital/wusool-website) | Site code, the Studio (`studio/`), and the `unpin-others` Sanity Function |
| Website CI | [`ci.yml` runs](https://github.com/wusool-capital/wusool-website/actions/workflows/ci.yml) | Checks, build, and deploy. Publishes start it through the webhook |
| Sanity Studio | [wusool-capital.sanity.studio](https://wusool-capital.sanity.studio) | Where editors write and publish |
| Sanity project | [Manage `qjvm6ww8`](https://www.sanity.io/manage/project/qjvm6ww8) | Members, API tokens, webhooks, CORS. Dataset `production` |
| Sanity MCP | `https://mcp.sanity.io` | Claude connector the skill uses to read, draft, and publish |
| Wusool Toolkit | [tools.wusoolcapital.com](https://tools.wusoolcapital.com/health) | Lead tools, gated reports, and their PDFs |
| Embed script | [`embed.js`](https://tools.wusoolcapital.com/embed.js) | Loaded by every website page |
| Report webhook | `https://tools.wusoolcapital.com/reports/webhooks/sanity` | Signed Sanity webhook for report publishes |
| Skills feed | [`manifest.txt`](https://d2f79t30q3y6bu.cloudfront.net/skills/wusool-content/manifest.txt) | The skill's current files, on S3 behind CloudFront |
| Skill source | [`.claude/skills/wusool-content`](https://github.com/wusool-capital/wusool-infra/tree/dev/.claude/skills/wusool-content) | The skill's instructions, published on push to `prod` |
| Wusool MCP | `https://toolkit-3-69-122-231.sslip.io/mcp` | Separate Claude connector for CRM data |
