# Deploying the lead-magnet tools

This module ships inside the existing toolkit container — there is no
separate build, image, or service to stand up. Deploy = merge to `dev`/
`main`, let `_deploy.yml` build and roll the toolkit stack, then do the
one-time, human steps below (secrets, DNS, the website embed). Re-deploys after that
are just merges; nothing below repeats except the "when it changes" items.

## 1. What ships automatically

`_deploy.yml` (`.github/workflows/_deploy.yml`) triggers on a merge and,
because this module lives under `server/`, always redeploys the `toolkit`
stack:

1. Build the bot's container image (this module's router, static pages and
   `embed.js` are included — `pyproject.toml`'s hatchling `packages =
   ["app"]` ships every non-Python file under `app/`, so no Dockerfile
   change was needed).
2. `tofu apply` the `toolkit` stack (dependency order: base → toolkit
   → postgres).
3. Run any pending Alembic migration — none is expected for this module,
   `tool_runs` and the `seller_roles` columns already exist.
4. Roll the container and poll `/health` until it passes.

No manual approval gate. Nothing below is part of this automatic path —
it's the one-time setup a human does before/around the first real deploy.

## 2. One-time: secrets

Runtime secrets live only in AWS Secrets Manager, at
`/wusool/<env>/toolkit` (`env` key inside the JSON blob). Add, don't
replace:

```bash
aws secretsmanager get-secret-value --secret-id /wusool/prod/toolkit \
  --query SecretString --output text | jq '.env | keys'
```

Confirm/add these keys under `env`:

| Key | Required? | Notes |
|---|---|---|
| `FIRECRAWL_API_KEY` | Yes, for `/compare` | Without it, `/compare` still serves — comparables just come back empty (the search step is skipped, not the endpoint). |
| `LEAD_MAGNET_FRAME_ANCESTORS` | No (has a default) | Defaults to `https://wusoolcapital.com https://www.wusoolcapital.com` in `config.py` — only set this if the embedding site's origin differs from that default. |
| `LEAD_MAGNET_POSTHOG_API_KEY` | No | PostHog project API key for report and lead events. Without it, no events are sent and the pages never load PostHog. The host defaults to EU (`LEAD_MAGNET_POSTHOG_HOST`). |
| `LEAD_MAGNET_PUBLIC_BASE_URL` | No | Public origin of the tools host, e.g. `https://tools.wusoolcapital.com` in prod. Makes the emails' Book a Call button a tracked redirect. Blank keeps the direct calendar link. Set dev to the dev tools host, or dev emails would count clicks on prod. |

No `CLAUDE_KEY` and no Bedrock access keys — Bedrock is reached through the
EC2 instance's own IAM role (`modules/bedrock-access`), which is already
granted in both `envs/dev.tfvars` and `envs/prod.tfvars`. Adding a key
setting here would recreate the exact problem this migration removes.

The app reads this secret itself at startup, through the instance role; no
secret file is written to the instance. A secret edit takes effect when the
container restarts (`docker restart toolkit-toolkit-1` over SSM, or the next
deploy), with no bootstrap re-run. Terraform-owned settings (`APP_ENV`,
`ATTIO_IS_TEST`) come from `runtime.env` and cannot be overridden from the
secret.

## 3. One-time: non-secret config (`envs/*.tfvars` + container env)

`server/.env.example` lists every setting `test_env_example.py` enforces.
The ones that matter for a real deploy, beyond the Bedrock model IDs (which
already default correctly):

- **`LEAD_MAGNET_ALLOWED_ORIGINS`** — empty by default, which **disables**
  the same-origin check on `/enrich`, `/analyze`, `/compare`,
  `/readiness/score` and `/buyer/apply` entirely (`api/dependencies.py`).
  Set it to the tools host itself before going live — e.g.
  `https://tools.wusoolcapital.com` in prod — since the tool pages are
  served from that host and their own `fetch()` calls carry it as
  `Origin`, not the website's origin. This is not a hard security
  boundary (`Origin` is forgeable), just what stops another site spending
  the Bedrock/Firecrawl budget through its own visitors. The same list
  drives CORS (`api/cors.py`) for the Astro website: add its origin
  (scheme, host, port, no trailing slash) to let it call the lead POSTs.
- **`LEAD_MAGNET_RATE_PER_HOUR`** (default `20`) — per-IP cap on the
  spend-money endpoints. Raise if a legitimate burst (a marketing push)
  would exceed it.

These aren't Terraform variables — they're container env vars sourced from
the secret's `env` map (see §2) or the compose file's defaults. If you need
a non-default value, add it to the secret's `env` JSON, not a `.tfvars`
file.

## 4. One-time: Terraform — second hostname

The `toolkit` stack already serves this module on a second Caddy hostname
on the same instance (`toolkit_extra_hostnames`,
`infrastructure/terraform/stacks/toolkit/variables.tf`) — no new instance,
no new ECR repo, no new secret:

- **prod**: `envs/prod.tfvars` sets `toolkit_extra_hostnames =
  ["tools.wusoolcapital.com"]` and `toolkit_instance_type = "t3.small"`
  already. Nothing to change here for a normal deploy.
- **dev**: unset — dev serves the tools on its existing bare-IP
  `sslip.io` hostname, no DNS or cert needed.

**Before the prod `tofu apply` that introduces (or changes)
`toolkit_extra_hostnames` runs**, point DNS at the toolkit Elastic IP
first:

```
Cloudflare: A  tools.wusoolcapital.com  -> <prod toolkit EIP>
            Proxy status: DNS only (grey cloud), TTL 60
```

Grey-cloud, not orange-cloud: Caddy requests a Let's Encrypt cert per site
address at config load (HTTP-01). If the DNS record doesn't resolve yet, or
Cloudflare's proxy is in front of it, the cert request fails and Let's
Encrypt's five-failures-per-hostname-per-hour limit kicks in — the fix is
then "wait an hour," not "fix DNS." Grey cloud also means `embed.js`'s 60s
cache-control isn't compounded by Cloudflare's own edge cache, so a
rollback (see §6) doesn't need a manual purge.

If this is already applied (check `terraform state show` for
`module.toolkit["prod"]...extra_hostnames` or just curl the hostname), skip
this step — it's one-time per hostname, not per deploy.

## 5. One-time: re-run the bootstrap document

A new `toolkit_extra_hostnames` value only takes effect once the instance's
SSM bootstrap document re-runs (it writes the Caddy site config from current
tfvars state, once, at bootstrap — not read live). Secret edits no longer need
this; the app reads the secret at startup. After §3–4:

```bash
aws ssm send-command --document-name wusool-toolkit-bootstrap \
  --instance-ids <toolkit-instance-id> --region eu-central-1
```

(Exact document name/instance id: `terraform output` in `stacks/toolkit`,
or check `modules/toolkit-ec2` for the SSM document resource name if it's
been renamed since this was written.)

## 6. Verify before changing the website

```bash
curl -s https://tools.wusoolcapital.com/health
curl -sI https://tools.wusoolcapital.com/embed.js   # cache-control: max-age=60, no X-Frame-Options
curl -sI https://tools.wusoolcapital.com/benchmark/ # 200, Content-Security-Policy: frame-ancestors ...
```

Submit each tool once against prod and confirm one `tool_runs` row and one
Attio record land — `is_test` should be `false` in prod (`ATTIO_IS_TEST`
env var), so don't do this against dev's own data expecting it to mirror.

## 7. Embed on the website

The website (`wusool-website`) loads `embed.js` from `src/layouts/Base.astro` and
`src/pages/reports/[slug].astro`. The steps below record how each tool first went live.

Always load `embed.js` with `async`: a synchronous script blocks the whole page while
the toolkit is down, and `defer` still holds up DOM-ready, which the menu waits on (AZM-163).

Each tool page is already final — `embed.js`'s `TOOLS` map points straight
at `/benchmark/`, `/readiness/`, `/valuation/`, `/buyers/` and
`/get-started/` on this host; there's no separate "old service" fallback
left to switch away from. Going live was adding the snippet to the site,
once per tool, **replacing** (not adding to) whatever Render/Vercel/Tally
embed is there today:

```html
<script async src="https://tools.wusoolcapital.com/embed.js" data-tool="benchmark"></script>
```

Do this one tool at a time, benchmark first (it already creates a full
Attio record and exercises the widest field set). **Buyer Network and Get
Started last**, and only after confirming one real submission lands
correctly — both replace a Tally form, so rollback means re-enabling Tally.
Treat them as the point of no return and do them in a low-traffic window.

Get Started is the one tool embedded as a modal rather than inline, because
it replaces a popup rather than a page section. Its snippet carries two
extra attributes, and `data-trigger` must select the button already on the
page:

```html
<script async src="https://tools.wusoolcapital.com/embed.js"
        data-tool="get-started" data-modal data-trigger="#get-started-btn"></script>
```

Check the selector against the live markup before pasting: with no matching
element the script does nothing at all, which looks exactly like a button
that was never wired up.

Rollback for any tool: revert the website commit that changed its `<script>`
tag. Nothing server-side needs to change.

### Gated reports

The Astro website reads reports and Insights from the Wusool Website Sanity project
(`qjvm6ww8`, dataset `production`) and embeds this server's report page. On a report publish
the server renders the page and prints the PDF, and that is all. Webflow cards, pins and
Insights are not its job any more.

Deploy this to prod with the website's DNS cutover. Until then the live Webflow site gets no
report cards. A short outage of the report pages is fine.

1. **Secrets.** In each environment's Secrets Manager `env` map (`/wusool/dev/toolkit`,
   `/wusool/prod/toolkit`) set:
   - `LEAD_MAGNET_SANITY_PROJECT_ID=qjvm6ww8`
   - `LEAD_MAGNET_SANITY_WEBHOOK_SECRET`: a new random string, the same as the Sanity webhook's
     secret
   - `LEAD_MAGNET_SANITY_WRITE_TOKEN`: an Editor token created in the new project (Sanity manage,
     API, Tokens). The old project's token does not work.
   - Remove every `LEAD_MAGNET_WEBFLOW_*` key. Settings load at startup, so restart the server.
2. **Webhook.** In the new project, API, Webhooks, create one reports-only webhook per
   environment. The Free plan allows two, and the website already uses both: "Deploy site on publish" (GitHub) and
   an older "Cloudflare Webhook" deploy hook that the website repo does not use. Delete the
   Cloudflare one first, so one slot is free.

   | Setting | Value |
   |---|---|
   | URL | `https://tools.wusoolcapital.com/reports/webhooks/sanity` (dev: `https://63-184-6-136.sslip.io/reports/webhooks/sanity`) |
   | Dataset | `production` |
   | Trigger on | Create, Update, Delete |
   | Filter | `_type == "report" && (delta::operation() != "update" \|\| delta::changedAny((title, slug, bodyFormat, body, html, htmlFile, interactive, freePages)) \|\| !defined(renderedHtml))` |
   | Projection | `{"type": coalesce(after()._type, before()._type), "slug": after().slug.current, "previousSlug": before().slug.current}` |
   | HTTP method | `POST` |
   | Secret | the `LEAD_MAGNET_SANITY_WEBHOOK_SECRET` value |
   | Drafts | off |
   | API version | `v2025-02-19` |

   The filter lists only the fields that change the rendered page, so the server's own save of
   `renderedHtml` never starts a second sync. Creates and deletes always pass. An unpublish
   fires as a delete.
3. **CORS.** In the new project, API, CORS origins, with credentials off, allow
   `https://tools.wusoolcapital.com`, `https://63-184-6-136.sslip.io`,
   `https://www.wusoolcapital.com` and `https://wusoolcapital.com`. Interactive reports fetch
   their file from `cdn.sanity.io` from the Toolkit's host.
4. **Existing reports.** The webhook only fires when a report changes. After the switch, run
   `uv run python -m app.modules.lead_magnets.scripts.backfill_report_pdfs` from `server/`. It
   renders each published report again and prints the PDFs that are missing. This also moves the
   pictures of migrated reports into the new project.
5. Add the **Insights & Reports** option to `lead_source_detail` in Attio.
   Without it, the org write for every unlock that names an organisation
   fails. A blank organisation writes the person only.
6. Unlock codes go out through SES from `LEAD_MAGNET_EMAIL_FROM`. The
   `wusoolcapital.com` domain is verified in eu-central-1, and the account
   has production access, so codes reach any inbox. The toolkit role's
   existing `ses:SendEmail` grant covers it, and no new secret is needed.

The image now carries headless Chromium (see `server/Dockerfile`), about
590 MB. It runs during a Sanity publish (about 2.4 s for the first playbook)
and for each PDF download (about 0.8 s). Each run uses about 300 MB RAM, one
at a time on the `t3.small`; a download still queued after 30 s fails. The
HTTP container is the same image, so downloads need nothing extra.

### Website analytics rollout (AZM-155)

Merging this is safe with the key blank: no page loads PostHog and no browser
event is sent. Before it goes live on the site:

1. Sign the PostHog DPA (EU) and publish privacy wording that names the
   analytics provider and says that visitors who accept tracking have their
   name, email and company linked to their activity.
2. Install the consent banner and the PostHog snippet on the website. The banner
   must set `localStorage["wusool_analytics_consent"]` to `granted` or
   `denied`, or call `WusoolAnalytics.setConsent(bool)`; see `static/README.md`.
3. Set `LEAD_MAGNET_PUBLIC_BASE_URL` in the secret's `env` map, then restart
   the container.
4. On dev, with a test email. Before the banner exists, accept tracking in the
   browser console on the tool page with
   `localStorage.setItem("wusool_analytics_consent", "granted")`, then reload.
   Finish a tool, and check `tool_*` and `lead_submitted` in PostHog Activity,
   and that the person's Activity lists the earlier `tool_*` events. Then set it
   to `denied` (or clear it) and reload: only an anonymous `lead_submitted`
   should arrive. Click the email button.
5. Look at the live event stream and confirm no event carries a form value.
6. Session replay is off until the PostHog project setting "Record user sessions"
   is on, so the deploy changes nothing by itself. Before switching it on, keep
   "Capture console logs" and "Capture network payloads" off, and have the
   privacy wording say that recording shows what the visitor types and sees.
   Then accept tracking, finish a tool through to its results, and watch the
   recording. Set consent to `denied` mid-session and confirm the recording stops.

## 8. The sweeper

`bootstrap.run_sweeper_forever()` is started as a background task in
`server/main.py`'s `_lifespan` and cancelled cleanly on shutdown. It runs
one `sweep_once()` pass immediately at boot (so a restart doesn't wait out
a full interval before draining a backlog), then again every
`LEAD_MAGNET_SWEEPER_INTERVAL_S` (default 300s). Each pass opens and
commits its own session, resumes any run stuck past
`LEAD_MAGNET_SWEEPER_STALE_AFTER_S` from whichever stage it failed at
(never re-spending on Bedrock — see the module README), and abandons
(alerts, stops retrying) anything past its retry ceiling. A pass that
raises is logged and does not stop the loop. Covered by
`tests/unit/test_bootstrap.py` (survives a failed pass, stops cleanly on
cancellation) and `tests/unit/test_sweeper.py` (one pass's behaviour).

Each pass also resumes pending Sanity report syncs (`report_sync` rows in
`tool_runs`) before the lead work. A report publish that a restart interrupts
is redone within 5 to 10 minutes, with no re-publish. Each job gets three
attempts in total, and a failed PDF print counts as unfinished. Then it is
`abandoned` and logged at ERROR (`insights_report_sync_abandoned`), so check
the logs after a deploy.

**Rollback caveat.** Before you roll back, wait until no `report_sync` row is
`running`. Each one succeeds or is abandoned within about 30 minutes. The old
code's sweeper cannot parse these rows and fails on them. The same applies if
the Toolkit ever runs old and new containers side by side for more than five
minutes. Today's in-place deploy on one instance overlaps for seconds.

Nothing to configure for this beyond the two interval settings already in
`.env.example` — no separate cron, Lambda, or endpoint needed.

## Summary — first deploy vs. every deploy after

**First deploy only:** §2 (secrets), §3 (allowed-origins/rate config), §4
(DNS + `toolkit_extra_hostnames`), §5 (bootstrap re-run), §7 (website
embed).

**Every deploy after that:** merge to `dev`/`main` → `_deploy.yml` does the
rest automatically. Only repeat §5 if a future change edits
`toolkit_extra_hostnames`; secret edits need only a container restart.
