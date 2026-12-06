# Changelog

Significant changes to the Wusool platform, newest first. This file records
product and operational milestones rather than individual implementation
details. Git history remains the source for commit-level changes.

The project has no version tags: merges to `dev` and `prod` deploy their
 respective environments. See [Delivery status](gitbook/operations-and-handover/delivery-status.md)
for current production evidence and open handover items.

## 2026-12-06

### Fixed

- Saving the Engine Profile no longer fails with "Your profile changed since you loaded it". The page now sends the profile version exactly as the server gave it, including when a proxy marks it weak.

### Added

- People choose which calendar events Scribe shows, such as meetings, solo blocks, focus time or declined events. The server labels each event with its type and the person's reply, and Scribe filters on the Mac, so a change shows at once.
- Scribe shows people's real Google Calendar meetings. They connect Gmail and Calendar from Scribe's settings, with the same grant the Engine uses. Connecting in either app covers both. `GET /desktop/calendar/upcoming` reads that grant live, and stores nothing. Sample meetings now reach only older Scribe versions on dev.
- Scribe 0.9.0 comes as two apps. WusoolScribe talks to production and WusoolScribe Dev to dev. Each has its server baked in, and its own bundle ID, data folder, sign-in session and update feed (`scribe/stable/`, `scribe/dev/`). The `scribe-release` workflow's channel choice is now `stable` or `dev`.
- Scribe sign-in with Google, on the server. Scribe opens the browser and Google checks the account. Scribe then gets a 30-day session that renews while it's used, so people sign in about once a month. Only active Wusool members can sign in, checked on every request. `GET /desktop/calendar/upcoming` now reads the signed-in person's calendar. Production asks Scribe to sign in first. The dev server still returns sample meetings to a signed-out Scribe. Before it works, `SCRIBE_PUBLIC_URL` must be set and its `/desktop/auth/google/callback` registered with Google.
- `ENGINE_SIGN_IN_EXTRA_EMAILS` admits listed outside addresses at Engine sign-in, for dev testers. Each still needs an active user row. Empty on prod, so prod is unchanged.
- The live Engine's Profile page shows the signed-in person's real details and saves edits to them. It lists only the real Google connection, with no demo connectors.
- The Engine ignores `ENGINE_SIGN_IN_EXTRA_EMAILS` in production, so a copied dev secret cannot admit outside addresses. The database URL fix now also covers `postgres://` and sync driver URLs.
- The prod Toolkit role may now store people's Google refresh tokens in Secrets Manager (`google_tokens_enabled`, AZM-187). Connect stays off on prod until `GOOGLE_CONNECT_ENABLED` is set.

### Changed

- Scribe sessions last 7 days instead of 30, and renew while Scribe is used. People sign in again only after a week idle, and their meetings and notes are not touched. Scribe 0.9.1 also keeps the session in a private file instead of the Keychain, which asked for a password after every update.
- Scribe signs in with Google at first launch and sends the person's session on every desktop call, instead of the shared desktop key. **Settings → Scribe Push** is gone. The server accepts the old key from older Scribe versions for 30 days after the release, then refuses it.

### Fixed

- The live Engine's name in the left nav now opens the Profile page. It was a plain label, so people could not reach the Connect Google button.

## 2026-12-05

### Added

- The dev Toolkit role may now store people's Google refresh tokens in Secrets Manager (`google_tokens_enabled`, AZM-187). The next dev deploy applies it; prod is unchanged.
- The backfill also carries each mandate's team, engagement terms, material cards and legacy counts. It moves person enrichment, meeting summary items and the two Attio search lists too. Email and calendar history moves onto delegated Google connections.
- A `/find-match` pairing reaches core as a counterparty, as the go-live plan models it, not as a mandate. A pairing is a deal that names both a buyer and a seller. The seller becomes a counterparty on the buyer's buy-side mandate, and the deal's stage sets its status. A buyer's first pairing opens its buy-side mandate, and later pairings join it. A pairing the dual write already mirrored as a mandate is retired once its counterparty lands.
- The AZM-184 backfill script copies the public tables into the new schemas. Users, organizations, people, roles, mandates and notes go through the dual-write mirror. Every other table is copied and re-keyed to core. Report mode rolls back after each area and lists every row that would not fit. Write mode is rerun-safe and stops on a database error. It never overwrites newer webhook data.
- People can connect their own Gmail and Calendar on the Engine's Profile page (AZM-187). It is off until `GOOGLE_CONNECT_ENABLED` is set. The interactions engine then reads each connected mailbox, with the usual 12-month backfill. Refresh tokens live in Secrets Manager, and Terraform has a new `google_tokens_enabled` switch for the Toolkit role.
- With `CRM_CORE_DUAL_WRITE` on, the interactions engine also files mail, meetings and sync positions under `comms`. Mailboxes read by delegation get a delegated connection row, which a later Connect takes over. Touchpoints and the purge are not mirrored. `INTERACTIONS_USE_DELEGATION=false` is for after delegation is revoked: mailboxes need their own grant, and a mailbox without one is paused, not failed.
- The Engine has a sign-in page at `/sign-in`. A navy panel shows a dotted globe with deal arcs leaving Dubai. The "Sign in with Google" button returns people to the page they asked for. A refused sign-in or a sign-out shows the same page with its reason. While the app loads after sign-in, the grey page shows the animated navy Wusool Capital logo in place of the plain "Loading…" text.
- Every old table now has its home in the new schemas (engine 0025). These are the kept tables (tool runs, command runs, matching, discovery, enrichment and feedback), re-keyed to core. They also include the late tables from the go-live plan: Attio sent values, auto-create keys, interaction review items and Scribe's user notes. They start empty: the AZM-184 backfill copies the rows.
- The GCC SME Benchmark's peer cuts and rules have their new home, `market.benchmark_peer_cuts` and `market.benchmark_rules` (engine 0024). Every row is copied with its id and its editor's Slack id. The benchmark tools still use the public tables until their cutover.
- The market tables hold the valuation tool's data (engine 0023, AZM-179). That is 983 comparable deals, 126 VC rounds, 268 listed comps and 123 valuation rules. Each row is verified and cited to its place in the file. The file's 225 sectors join the reference sectors. The tool still reads its file until the cutover.
- Every remaining public column now has a home in `core` (engine 0022). The interactions engine writes its connection strength score to the core interaction stats too. A buyer role's deals introduced and converted reach `core.buyer_roles`. The raw-input log takes a `backfill` source for the AZM-184 backfill.
- A refused Google sign-in, or a sign-out, now lands on `/signed-out?reason=…`, a plain page the Worker serves without a session. Before, the person looped back to Google. The deploy check now accepts either gate, Access or Google, and still fails on any open page.
- The audit log names who made an edit in Attio. A workspace member's change is recorded as that person; API-token and system changes still show as Attio. Email and domain changes are recorded on their person or organization, and `core.users` keeps field history (engine 0021).
- A Sign out button beside your name in the live Engine. It ends the Google session, or opens Access's logout page where Access is still the gate.
- Two material cards for mandates, Deal memo and Buyer universe, so the backfill can carry Attio's deal memo and buyer universe flags (engine 0020).

### Changed

- The Engine's Firm nav link Reports is now Studio, and it opens the production Sanity Studio (`wusool-capital.sanity.studio`) in a new tab. Before, it opened Sanity's project list.
- Cloudflare Access is gone from the Engine. Sign in with Google is the only gate on engine-dev and the live Engine (AZM-187). The Toolkit ignores the Access header and the Worker always checks the session cookie. The Terraform Access resources and the deploy-switch repository variables are removed.
- engine-dev no longer uses Cloudflare Access. Its Access app is removed, and Sign in with Google is the only gate there (AZM-187). The live Engine followed once its Access app was removed.
- A deal whose Attio stage is a status (On Hold, Passed, Lost or Failed) now reaches `core`. It takes the status that title names and keeps its last real stage from the stage history, or Lead when it has none. The dual write skipped these deals before.

### Fixed

- Connecting Google mailboxes (AZM-187) could not reach the database once deployed. Its `DATABASE_URL` was not switched to the async driver. Every connections lookup failed, so the interactions engine skipped its `comms` rows. It now converts the URL like every other module.
- The dual write no longer records an event with no change for a value its column rounds. A score of 33.333 is stored as 33.33, and every rerun used to see a difference.
- The core gap report counts only gaps it cannot explain, so `CORE_GAP_THRESHOLD` can return to 0. Deals whose client has no role, inactive or second seller roles, and domains another organization owns are listed as expected. Link gaps show sample codes from both sides.
- The Engine profile page's Log out now ends the session. Before, it only opened the signed-out page, so the person stayed signed in.
- Sign-in can no longer send someone to another site through a crafted return address. A tab or newline in it (`/%09/evil.com`) passed the check, and browsers drop those characters, so the address became `//evil.com`. The Toolkit and the Engine's Worker now refuse such addresses and open Home instead.
- Every material card now has its statuses in the reference data. Without them no card could be saved, not even as Not started. Agreements move from drafted to sent and signed, documents from drafted to approved, and the data room goes live.
- Sign in with Google for the Engine (AZM-187), next to Cloudflare Access. The Toolkit verifies the Google ID token (Workspace domain, verified email), sets a signed `engine_session` cookie, and checks the person on every request. Off until `GOOGLE_OAUTH_CLIENT_ID` and `ENGINE_SESSION_SECRET` are set.
- The Worker can keep signed-out visitors off the app files (`GOOGLE_SIGN_IN=true` plus the `SESSION_SECRET` Worker secret). The `engine-frontend` stack has `dev_access_enabled` and `prod_access_enabled` flags to remove each Access app at cutover.
- `@wusoolcapital.com` and `@dopaminecap.com` addresses of one name are one person at sign-in (`ENGINE_EMAIL_DOMAINS`).
- `UserTokenSource` in `google_workspace`: a person's own Google refresh token, with domain-wide delegation as the fallback until they connect. Not wired into `interactions` yet.

## 2026-12-04

### Added

- Dual write to the new `core` schema, off by default behind `CRM_CORE_DUAL_WRITE`. The Attio webhook, nightly resync, deal approval, lead tools and Scribe fill their `core` rows in the same transaction (AZM-186). Each write is logged as an event. A row the core schema cannot hold is skipped and counted, and the public write still saves.
- A nightly core gap report. After the full resync it compares the public and `core` rows, and the run fails when the unexpected gaps exceed `CORE_GAP_THRESHOLD` (default 0). The workflow then sends a "Core mirror gap" notice. Deals that `core` cannot hold yet, because their stage is unmapped or they have no owner, are listed as expected and do not count. A deal with an empty Deal Owner takes the person who created it in Attio as its owner.
- Engine API: `GET` and `PATCH /api/v1/me` read and edit the signed-in person's profile, roles and permissions. `POST /api/v1/auth/logout` signs out.
- `Idempotency-Key` on `POST /api/v1/buyer-roles` and `POST /api/v1/seller-roles`. A retry with the same key returns the first result and does not create a second role.
- Organization and person search for the Engine: `GET /api/v1/organizations?q=` and `GET /api/v1/people?q=`.
- Dual write fills the `core` link tables: organization types and focus, categories, buyer geographies and target sector, and seller sectors. Attio titles become reference codes through `ref`. A title `ref` cannot map yet is skipped and counted, and its row still writes. The core gap report compares these links.
- Reference data for the Engine, seeded from the Attio schema and live option lists (AZM-216). It covers 11 mandate stages, with General Supply as the eleventh, and the stage map from Attio deal titles. It also covers statuses, sectors, organization types, categories, countries, regions, and the option maps the dual write reads. The stage position check moves to 1 to 11.
- Dual write fills the `core` interaction stats for organizations, people and deals: touches, last channel and subject, and owner and strongest connection. An owner Attio does not know stays empty while the record writes.
- Dual write also carries Attio's legacy ids, the organization avatar and person roles to `core`. Buyer and seller roles keep Attio's own `legacy_entry_id`, not the current entry id.

### Changed

- The nightly resync runs the core gap report only while `CRM_CORE_DUAL_WRITE` is on. While it is off, nothing writes `core`, so every row would have read as a gap.
- General Supply, the 11th Attio deal stage, is now the first stage in the Engine's stage list and in `ref.mandate_stages` (position 1). It is an early bucket, so a General Supply deal never counts as a mandate.
- Buyer role reads show the company's type and "do not contact" flag from `core`. Seller role reads show the latest note linked to the role. Roles with no core row keep empty values.

## 2026-12-03

### Added

- The Engine schema, built beside the old `public` tables (AZM-182, AZM-208). It has 140 tables in 12 schemas (`ref`, `core`, `intake`, `market`, `comms`, `outreach`, `work`, `docs`, `dataroom`, `firm`, `audit`, `usage`). It adds the `util` functions and PGMQ with 20 queues. Four materialized views in `analytics` refresh every 10 minutes through pg_cron. `firm.referrals` and unpublished partners hold the website's Refer and earn form. It is structure only: no rows are seeded and nothing is backfilled. Nothing reads or writes it yet, and the old tables are unchanged.
- Scribe has a new home screen. It lists upcoming meetings with **Join** and **Start notes**, and recent notes beside them on wide windows. A detail panel shows each meeting's call link, people and description, and **Settings → Calendar** holds the join preferences. A **Continue with Google** screen is in place for Google sign-in (AZM-213).
- On macOS, Scribe's menu-bar icon opens a panel instead of the old menu. It shows the next three meetings today, opens the first with its details, and lets you join a call and start notes in one click. It also has the recording controls, **Settings** and **Quit**.
- New desktop endpoint `GET /desktop/calendar/upcoming` returns the meetings Scribe shows. The dev server returns sample meetings, so Scribe can be tested end to end before Google Calendar is connected. Prod answers that no calendar is connected.
- The Toolkit server has a `POST /refer` endpoint for the form on wusoolcapital.com/refer. Each submission is stored once in the `tool_runs` ledger, and a repeat with the same `submission_id` adds no row. The submitter gets a confirmation email. The team gets a notice with the form details and page source, sent to the same recipients as the other lead tools. Nothing is written to Attio. The website form still needs wiring to the endpoint in a separate change.

## 2026-11-30

### Added

- The `wusool-content` skill can now be installed once. A small loader skill downloads the latest instructions from a new `skills-feed` S3 and CloudFront stack on every run, which `prod` pushes keep current. Staff no longer need a new zip when the skill changes. The org owner must allow the feed's domain for Claude's code tool.

### Changed

- The report tools now read the website's Sanity project (Wusool Website) instead of Insights and Reports. Reports published there open for readers and download as a PDF once the Toolkit's `LEAD_MAGNET_SANITY_PROJECT_ID` points at it.
- A report publish now only renders the page and prints the PDF. The Toolkit no longer writes Webflow cards, pins or Insights articles, because the new website reads Sanity directly. The webhook ignores Insights, and the `LEAD_MAGNET_WEBFLOW_*` settings are gone. Reports are rendered again once, so their pictures move into the new project. Deploy to prod with the website's DNS cutover.
- The `wusool-content` Claude skill now publishes to the Wusool Website project. Reports and insights need an SEO title, SEO description and, for insights, an H1, or the website's update stops. Rich-text reports are plain paragraphs and lists, and insights are rich text only.
- GitBook's operations, user guide and diagrams now describe the Wusool Website Sanity project and the Cloudflare-hosted website. Webflow and whole-page Insights articles are gone from them.
- READMEs, runbooks and internal docs now match the code. Two unsafe steps are gone: running `alembic upgrade head` through the RDS tunnel, and handing Scribe a login for prod `meetings` (the `scribe_pub` role stays NOLOGIN). The Attio resync runbook now says the nightly workflow always targets prod.
- The Publish with Claude setup in GitBook now lists the org owner's steps, including allowing the skills feed domain `d2f79t30q3y6bu.cloudfront.net`, and the new `wusool-content-loader.zip`.
- New GitBook page, Update the Claude skill. It covers how skill changes reach the S3 skills feed, updating the bucket by hand, and rolling back.
- New GitBook page, Wusool website architecture. Its diagram shows how the website, Sanity, the Toolkit, the Claude skill and the MCP connect, with links to each.
- GitBook: Sanity now refuses a report's HTML bundle over 20 MB, and Publish stays off until a smaller file is uploaded. The Sanity pages and troubleshooting table say so.

### Fixed

- Dual write on prod failed its first webhook: the app role could not delete from `core.person_emails`, and the error took the public write down with it. It was switched off after a minute. Engine 0019 grants DELETE on the ten tables the dual write replaces. Any database error in a core write is now skipped and counted, so the public write always saves. CI runs the core tests with the app's own rights.
- An interactive report no longer changes size when its live copy loads. The live copy now scales to fill the frame, like the static copy. Before, pages shrank from about 1146 px to 794 px on a laptop.
- A Sanity report publish is no longer lost when the server restarts mid-render, such as during a deploy. The webhook saves a sync job before it replies, and the sweeper retries it, up to three attempts. A failed PDF print is retried the same way.

## 2026-11-26

### Fixed

- The Valuation page showed a valuation under $1 million as "$0.0M". It now shows whole dollars (AZM-205).
- The Valuation page's DCF taxed Qatar and Bahrain at 20% and changed a typed 0% tax rate to 20%. It now keeps 0%, as the server does (AZM-205).
- The Valuation form lost the lead without a message when owner salary or last-raise revenue was negative. It now shows a field message (AZM-205).
- The Get Started form lost the lead on "8.5" years or negative revenue, and read "12abc" as 12. It now rejects these with a field message and still accepts a loss-making EBITDA (AZM-205).

## 2026-11-25

### Changed

- Dev's database moves to Postgres 18, upgraded in place, with pg_cron preloaded through a new parameter group (`cron.database_name = wusool_crm`). Prod stays on Postgres 16 until AZM-183. The new Terraform settings (`allow_major_version_upgrade`, `apply_immediately`, `enable_pg_cron`) default to off.
- Prod's database is set to move to Postgres 18 the same way, in place, with pg_cron preloaded (AZM-183). It upgrades when this change is deployed to prod, with several minutes of downtime.
### Added

- The lead tools accept calls from the Astro website (AZM-206). The Valuation, Readiness and Benchmark endpoints answer the browser preflight and allow the origins in `LEAD_MAGNET_ALLOWED_ORIGINS`. Add the website origins to that secret before the site posts.
- `/enrich` uses the page's meta description when it is usable, and skips Firecrawl and Bedrock in that case.

### Removed

- The `buyer_intel`, `vertical_kb` and `graph_edges` tables, with their models, and the `vector` extension. All three were empty and never written. Migration `ded7cf3cd954` refuses to drop a table that holds a row. This clears the way for the Postgres 18 upgrade (AZM-181).

### Changed

- Local Docker Compose and the CI schema and integration jobs run Postgres 18 (`pgvector/pgvector:pg18`), the version dev moves to next. Run `docker compose down -v` once to reset an old local volume.

## 2026-11-19

### Fixed

- The benchmark's report text printed every non-money value as a percentage in tech mode. Revenue for stage read "At 40000% you are...", and revenue per dollar raised read "0%". It now reads "At $40k" and "$0.04".
- The same text on the server printed whole percentages as "100.0%" where the page printed "100%". The server now matches the page, and a test runs the page's script and compares both.
- Small dollar amounts on the page printed as "$0k". Amounts under 1,000 now print whole.

- Adding or editing a buyer or seller through the MCP crashed when a field held a date, such as `foundation_date`. The MCP sends dates as text, and the write expected a date. Every date field was affected.
- The same gap hit every typed field sent as text, 38 in all. That covers amounts, numbers, percentages, yes/no values, and a list for comma-joined text such as `hq_country`. Nothing was written by the failed calls.
- Values now convert the way file uploads do, for `add_*`, `edit_*` and `bulk_import_*`. A date and time keeps its date, and a text for a list-valued field becomes its list.
- A yes/no filter in `list_buyers` and `list_sellers` accepts `"true"`, `"false"`, `"yes"` and `"no"` as well as true and false.

- Pale text in the lead tools was too faint to read. The metric labels in the benchmark were at 1.9:1 contrast. Readiness, buyers, get-started, report and valuation had the same grey. Text now reaches at least 4.5:1, and the layout and fonts are unchanged.

### Changed

- A refused field now says what it needs, such as "must be text", and tells the agent to call `list_field_options` for those fields.
- An unexpected failure in an MCP tool now tells the agent something failed on our side, with the error type. It used to say only "Error executing tool". The full error is still logged.
- `list_field_options` gives each field a `value_format`, such as "a date, YYYY-MM-DD" or "a number in percent points: 18 means 18%". The server instructions and the add and edit tool text say to look fields up before setting them.
- The user guide has a Wusool MCP section with the steps to add and connect the Claude connector, using the Toolkit's production address `https://toolkit-3-69-122-231.sslip.io/mcp`. It is linked from Choose a tool, the products table, the glossary and troubleshooting.

## 2026-11-18

### Changed

- `get_buyer` and `get_seller` in the MCP now take up to 100 `role_ids` and return `{records, not_found}`, so ranking buyers by a number no longer needs one call per row. The input changed from `role_id` to `role_ids`.
- `list_buyers` and `list_sellers` return up to 50 per page and take `offset`; a truncated page returns `next_offset`. Before, a second call returned the same 50.
- `list_buyers` and `list_sellers` now filter only through a `filters` list of `{field, op, value}`, replacing the named filters such as `target_vertical` and `check_size_usd`. Nothing MCP-related was live, so nothing breaks.

### Added

- The new `record_filters` module holds the filter logic for buyers, sellers and their companies. It has one catalog of every data column, the operators each kind takes, and the SQL. The Engine can adopt it later.
- The MCP can filter on any of those columns: equals, in, contains, ranges, and set or not set. That includes the company's region and sector focus, and computed columns such as benchmark score.
- `list_field_options` now returns every filterable column with whether it is editable and the operators it takes, and takes `fields` to return just those keys. `get_buyer` and `get_seller` return an advisor template by default and take `fields` to read exact columns. `return_all` gives every column for up to 25 ids, but only when the template lacks what the advisor needs.

### Fixed

- Finding or editing a buyer or seller no longer returns a role Attio already deleted. Attio's delete event left it marked active until the nightly resync, so the MCP could find a role it then reported as not found. Slack's name search had the same gap.
- A role Attio deleted is now skipped everywhere, not only in the MCP. Adding a buyer or seller no longer refuses it as "already existing", and loading a role by id no longer returns it. The Slack add and organization pickers, the bulk upload check, meeting note matching, match search and enrichment skip it too. Companies Attio deleted were already skipped.

## 2026-11-17

### Changed

- The November release notes and delivery status no longer mention the web find-match app, which clients don't have yet.

### Added

- The November 2026 release notes are in GitBook, covering 15 October to 17 November.
- The delivery status page now lists the Engine, MCP, web find-match and Scribe 0.8.7, and drops n8n.

### Changed

- The Reply button in the internal lead notification emails now copies `contact@wusoolcapital.com`
  on the draft, so the whole team sees the thread. Gmail's own Reply link is unchanged.

## 2026-11-16

### Changed

- The live Engine no longer shows the Demo badge under its logo. The demo build keeps it.
- The Engine's GitBook link now opens the Wusool docs space directly.
- In the live Engine, nav links for pages without a backend are greyed out and cannot be
  clicked. Sign-in opens Buyers instead of Home. Only Buyers, Sellers and the links out stay active.
- The Engine's buyer and seller edit forms now have two sections, Buyer or Seller details and
  then Company details, with no repeated fields. The seller Geography field is gone, because it
  only repeated the HQ country or the region. A buyer's geography is now labelled Target geography.
- The Engine's edit forms now cover everything Slack's edit-buyer and edit-seller can change. The
  company sector and the HQ country are editable. A seller's open to selling is the exact Attio
  appetite signal, not a three-way summary. A new buyer picks from every vertical Attio allows,
  not only those already in use.
- The Engine's buyer and seller drawers and edit forms now keep two sectors apart. The company's
  sector is shown at the top. The role's own sector, a buyer's target vertical or a seller role's
  sector, is shown under Buyer or Seller details, read only.
- A seller in the Engine with no sector of its own now shows its company's sector. The Sellers
  sector column, filter and search use it too. Before, most sellers had none.
- Web addresses in the Engine's buyer and seller drawers are now links that open in a new
  tab. This covers the website, LinkedIn and the logo. A long address shows only its domain.
- AWS CloudTrail now has one trail instead of two. Dev and prod share one AWS
  account and both trails were multi-region. Every event was recorded twice, and
  the second copy cost about $20 a month. Prod keeps its trail. Dev's trail is
  removed with `enable_cloudtrail = false`, and its log bucket stays.

### Added

- People can carry a lead source, like organizations (AZM-159 PR 5). Attio
  Person has new Lead Source and Lead Source Detail fields, and Postgres
  `person` mirrors them. Lead Source Detail gains "Email sync" for records the
  interactions engine creates.
- Deals get five interaction fields in Attio and Postgres (AZM-159 PR 6): last
  and next interaction, last subject, last owner and connection strength. The
  engine will roll them up from the deal's buyer and seller.

- The interactions engine can empty a field in Attio, such as a passed "next
  interaction" (AZM-159). A strength with no recent interactions drops to Very
  weak instead. Tested on live Attio with throwaway records.
- The interactions engine can create a Person and an Organization from email (AZM-159 PR 5),
  tagged Lead Source Detail "Email sync". It has been on in production since 16 November, up to 20 Persons a round. A shared
  address or domain goes to a review table, and new cases are posted to Slack daily. Sender display names are now
  stored for the new Person's name.
- New Persons the engine creates are named from the address when the sender has no display name:
  `sinan@lokam.ai` becomes Sinan. Shared mailboxes such as `info@` keep the full address. Persons
  already created are not renamed.
- Attio's Companies and People are left in place and no longer updated (AZM-159). Organizations and
  Person carry the relationship fields, and their lists are untouched.
- Hugo's mailbox will not be read (AZM-159). Strength and strongest user stay as seeded on records he
  leads: 447 Organizations and 733 Persons. Their dates, subject and owner still update.
- The seed script now says whether each object was marked done, and how many records it read.
- Contact creation skips `help@`, `invite@` and `support@` senders from now on. Records already created
  are left as they are.
- The interactions engine can keep five fields current on each Deal in Attio (AZM-159 PR 6).
  They are last and next interaction, last subject, last owner and connection strength, taken
  from the buyer and seller together. It has been on in production since 17 November.
- A record deleted or merged away in Attio no longer keeps the stale-sync alarm on. The
  engine logs it as gone and moves on (AZM-159).
- The interactions engine is live in production (AZM-159). It keeps Attio's last
  interaction and connection strength current on Organizations and People. About
  4,200 records were filled in on 16 November. A production alarm watches for a
  stalled sync.
- The interactions engine can write its fields to Attio (AZM-159 PR 4). It
  sends only changed values, slowly, and only in production. It is off until
  the shadow-week gate passes. A seed step first records what Attio holds. A
  production alarm watches for a stalled sync. The numeric score behind each
  strength is stored in Postgres only.
- `attio_sent_values.baseline` holds the seed's baseline for each field
  (AZM-159 PR 4). It replaces separate prefixed rows.

- Three Postgres tables for the interactions engine's Attio writes
  (AZM-159 PR 4). Nothing writes to them yet.
  - `attio_sent_values` keeps the last value sent per record and field, so
    unchanged values are never resent.
  - `interaction_review_items` keeps shared domains and emails for review.
  - `auto_create_keys` keeps records the engine created, so a retry never
    creates twice.
- `connection_strength_score` on `organizations` and `person`: the numeric
  score behind the label. Postgres-only.

### Fixed

- A seller in the Engine no longer shows a "Sector (this role)" field that always read Not set. Attio
  has no sector on a seller role; a seller's sector is the company's, shown under Company details.
- A seller drawer in the Engine no longer starts its header with a stray comma when the
  seller has no sector.
- Editing a seller's extra fields in the Engine, such as the company description or
  LinkedIn, now saves. Before, a seller edit that changed only those fields failed with
  "send at least one field". An edit that also changed a profile field saved the profile
  field and dropped the extra ones.
- Editing a buyer or seller field to empty, in Slack or through the MCP, now
  empties it in Attio too (AZM-159). Before, only the database changed, and
  the next sync brought the old value back. List fields are never emptied.

## 2026-11-15

### Added

- The live Engine at `engine.wusoolcapital.com` is prepared: its own Worker (`wusool-engine-prod`), Access
  application and deploy path, reading the production Toolkit. It goes live after the stack is applied and
  `prod` is promoted. See Release the Engine in the deployment guide.
- Cloudflare Access for the Engine now also admits `@dopaminecap.com` addresses, because the
  advisors' Attio members still use them. It is `var.allowed_email_domains` in the `engine-frontend` stack.
- The Engine's Buyers and Sellers pages can run on live Toolkit data. A new `crm`
  module serves buyer and seller roles under `/api/v1`. It filters, searches and
  pages on the server. Edits go through the same Attio-first write path as Slack
  and the MCP.
- A new `engine` module returns each page's payload. Add to deal, New lead and
  the owner approach stay greyed out until their phases.
- Engine sign-in is Cloudflare Access. The Toolkit checks the Access token and
  finds the person in `users` by email. The Engine's Worker proxies `/api/v1/*`
  to the Toolkit, and `VITE_DATA=live` switches the pages over.
- Engine writes appear in `command_runs` as `engine`.
- Four read-only MCP tools. `get_buyer` and `get_seller` show every field of a
  record. `list_buyers` and `list_sellers` filter by vertical, region, check
  size, status and more, up to 50 results. `check_buyer` runs the `/check-buyer`
  check, and `list_field_options` gives each field's allowed values.
- Benchmark peer dataset in Postgres. The GCC SME Benchmark's peer anchors, revenue
  bands and metric weights moved from code into two tables (new `benchmark_data`
  module), seeded from the original dataset. Scores don't change. Each row says who
  last changed it, by name, and when. There is no version history yet.
- Advisors can read and edit that dataset from Claude: `get_benchmark_overview`,
  `get_peer_cut`, `edit_benchmark_peer_cut`, `edit_revenue_band` and
  `set_metric_weights`. Edits are checked, saved straight away and applied to the
  public benchmark. Claude reads a row first and tells the person what it held.
- If the peer dataset tables can't be read, benchmark scoring uses the original dataset
  instead of failing, and the page script is served uncached. A submission is scored
  once, so the visitor's report, the Attio write and the emails always agree. The page
  script is kept for 30 seconds on the server.
- Benchmark rows keep the editor's Slack user id and their name when they edited, so
  "who made that change" is unambiguous.
- A benchmark peer set's anchors can be edited one percentile at a time, for example
  just the median. `edit_buyer` and `edit_seller` no longer need `fields` in the
  schema: an edit with none still gets the same "send at least one field" answer.
- MCP add, edit and bulk-import descriptions now mark the required keys. The benchmark
  edit descriptions list the valid metric keys for each mode.
- Every MCP tool call, read or write, now leaves an `mcp.tool_called` activity for the
  signed-in person (tool, result and duration, never the arguments). Benchmark edits
  also leave `benchmark.peer_cut_edited` or `benchmark.rule_edited` activities.
- The benchmark page loads its data from `GET /benchmark/20-data.js`, built from the
  tables. If the database can't be read it serves the original static copy.
- Wusool MCP v1 (AZM-168). Advisors connect Claude once with their Slack
  sign-in and can find, add, edit and bulk-import buyers and sellers. No new tables.
- Adds and edits from Claude are saved straight away, Attio first. A bulk list is
  saved only after the person confirms the preview. A company that already holds
  the role comes back as the existing record.
- MCP sign-in is OAuth 2.1 with PKCE and stateless signed tokens. Only active,
  non-guest members of the Wusool Slack workspace get in. A refresh refuses
  someone who has left, and every write is attributed to the person.
- The MCP is served at `/mcp` once `MCP_PUBLIC_URL` and `MCP_TOKEN_SECRET` are
  set. The Slack app must list `<MCP_PUBLIC_URL>/mcp/oauth/callback` as a
  redirect URL.
- The Wusool Engine frontend, built by the advisors' team, now lives in `engine/`.
  It deploys from this repo to Cloudflare Workers at engine-dev.wusoolcapital.com.
  Cloudflare Access gates it with an email one-time code for `@wusoolcapital.com`.
  The `workers.dev` and preview addresses are off, so the app is only reachable
  behind that sign-in.

### Changed

- A field can now be emptied from the Engine and through the MCP, not only from Slack. Send
  null (or a blank value) and the field empties in Attio and Postgres. Before, the MCP
  skipped the null yet still reported the field as changed. Checklists backed by a required
  column, such as sector focus and geography, can change but not be emptied.
- The Engine's buyer and seller drawers now show the extra Slack fields, such as investment
  strategy and EV ceiling. They also show each contact's email. These were only visible in
  the Edit form. A field with no value is left out.
- The Engine's Check size, Min. EBITDA, Revenue and EBITDA filters use a two-handle slider
  with named steps ($200K, $5M, $1B+) instead of Min and Max boxes in $M. This stops 200K
  and 200M being mixed up. Rows with no value stay hidden while a range is set.
- The documentation check in CI and in `checks.sh docs` now lints every page a branch
  changes, not only the lines it adds. A page that grows past its length limit fails the PR
  instead of failing the push to `dev` afterwards.
- The Engine frontend folder was renamed from `engine/` to `engine-frontend/`.
- Sign in with Slack moved from `matching_engine` to a new `auth` module, shared
  by the web app and the MCP. The web sign-in behaves as before.
- `mcp` activities are now attributed to the person's Slack user instead of
  `system/mcp`.
- Page views and time on page now go to PostHog, only after a visitor chooses
  Accept all. `embed.js` adds `$pageview` and `$pageleave` to the Webflow pages
  with no replay or autocapture. Tool pages send them only when opened
  directly, so an embedded tool is not counted twice.
  `GET /analytics/config` sends a CORS header for `wusoolcapital.com` so the
  website can read it. Clicks on the Get Started and Buyers buttons are counted
  as `cta_clicked`, with the button name only. A Website Metrics dashboard in PostHog shows traffic,
  tool funnels, leads, bookings, reports and consent choices.

## 2026-11-14

### Changed

- Scribe meeting notes (AZM-173). While recording, the screen splits into
  the transcript and a notes editor, with a draggable divider. A floating
  notepad, opened from the app or the menu bar, stays on top of other apps.
  Notes are saved per meeting and sent with the push, and the summary prompt
  gives weight to them. The Attio note shows them under "Advisor notes". Notes stay editable after a push and sync through
  `PUT /desktop/meetings/{install_id}/{local_recording_id}/user-notes`.
  Migration `b7e1c4d8a203` adds `meetings.user_notes`.
- The buyer add behind `/add-buyer` now lives in `ddl_commands/api/buyer_write.py`
  (`write_buyer_add`), so MCP v1 can call it without Slack (AZM-167).
  `/add-buyer` behaves as before.
- Bulk upload of buyers and sellers (AZM-167). `preview_buyers` and
  `preview_sellers` check a list of up to 1,000 rows and write nothing. If any
  row is invalid, the whole list is rejected. Each bad row gets its exact
  problem, so Claude can fix it and send it again. Otherwise `commit` adds the
  new rows in the background, and `status` reports added, skipped and failed.
  Rows already in the CRM are counted as skipped, and a rerun adds nothing twice.
  The MCP tools that call these come with AZM-168.
- `/bulk-buyer` and `/bulk-seller` add many profiles from a CSV or Excel file
  uploaded in Slack (AZM-167). The bot checks the whole file first. If any row
  is invalid, nothing is added and every problem is listed by line and column.
  A valid file shows a confirm step, and the bot posts the result when the rows
  are added. The Slack app needs the `files:read` and `files:write` scopes, the
  two commands, and a reinstall.
- A new Terraform stack, `stacks/assets`, creates a public bucket that holds the
  two template files, under `templates/` only. Apply it out of band, then set
  `BULK_TEMPLATE_BASE_URL` to its `templates_base_url` output. The templates
  are built from the field definitions, and a test fails when they drift.
- The buyer edit behind `/edit-buyer` now lives in
  `ddl_commands/api/buyer_edit.py` (`write_buyer_edit`), so MCP v1 can call it
  without Slack (AZM-171). `/edit-buyer` behaves as before.
- `command_runs.invoked_via` accepts `mcp`, and activities have an `mcp`
  source (AZM-171).
- Attio deals now have 10 stages instead of 20 (AZM-169): Lead, Qualified,
  Engaged, Mandate signed, Preparation, Outreach, Non-binding offers, Due
  diligence, Closing, Closed. A new `deal_status` field says whether the deal is
  Active, On hold, Passed or Lost. All 124 deals were moved in Attio; a deal
  that was On Hold, Passed, Lost or Failed went back to its last real stage.
  Stage history is kept.
- `ensure-schema.ps1` now seeds the 10 stages and `deal_status`, and no longer
  copies the old stages from SOURCE's native pipeline.
- Lead magnets now create their Attio deal at stage Lead with status Active
  (AZM-172). They wrote the old Inbound stage, so new lead-magnet deals failed
  to save after the stage change.
- Match approval now promotes a Lead deal to Qualified (AZM-172). It looked for
  the old Inbound stage, so it never found one and left Lead deals where they
  were. A deal it creates also gets status Active.

### Added

- Postgres `deals.deal_status`, filled by the webhook and the nightly resync.
- `migrate-deal-stages.ps1`, the one-off script that did the Attio migration.

## 2026-11-12

### Changed

- The shadow-week report now counts a company as Very weak when Attio has a
  label but we have no interactions (AZM-159). Before, it left them out.
  Attio labelled 87% of those Very weak.

### Added

- The shadow-week report can save each company's Attio label next to our raw
  score (AZM-159). The file holds ids and numbers only. It is used to tune the
  label cut-offs without guessing.

## 2026-11-11

### Added

- A shadow-week report compares the interactions engine's connection strength
  with Attio's own for each company (AZM-159). It only reads, and it prints
  counts. It decides whether the engine may start writing to Attio.

## 2026-11-10

### Fixed

- Meeting summaries work out relative dates such as "this weekend" from the
  meeting date, so the gist, notes and next steps give the same date. The
  first mention shows the date in brackets.

## 2026-11-09

### Fixed

- Session replay on the lead tools now hides name, email, phone and LinkedIn
  fields. It also hides the report's "code sent to" line and the readiness
  "Prepared for" line. Company and revenue stay visible.

## 2026-11-08

### Added

- Scribe 0.8.5 separates speakers in imported audio, using the imported file
  as the meeting audio.
- Scribe 0.8.5 adds **Change Speaker** to move transcript lines to another
  voice, to the user, or to a new speaker the separation missed.

### Fixed

- Scribe 0.8.5 plays voice samples through the Web Audio API, since the
  macOS webview can't play `blob:` audio. The sample is each voice's
  longest line.
- Scribe 0.8.5 voice samples play on the current output device after
  headphones disconnect, instead of going silent.

- Proofread no longer renames people to words from the user's vocabulary or
  to speaker names. Every change must sound like the words it replaces, and
  a batch's prompt only carries the names and words something in it sounds
  like.
- Scribe 0.8.4 auto-names a voice only on a clear match and marks it for the
  user to confirm. Accept All lists name changes before applying them.

### Changed

- Meeting summaries lead with a 2–3 sentence gist. Next steps, decisions
  and notes by topic follow, plus a deal signal for buyer, seller and
  investor meetings. Notes grow with the meeting instead of a fixed 1,500-word cap.
  The Attio note, Scribe and the matching engine all get the new order.
- Proofread sends the meeting's speakers, title and the user's own
  vocabulary, on top of a default list of deal, finance and GCC terms. The
  server rejects rewrites and reports lines it couldn't check. A labelled
  test set scores models: Sonnet 4.6 caught 18 of 19 errors, no false fixes.
- Matching reads each meeting summary whole instead of cutting it at 3,000
  characters. Each prompt holds up to 24,000 characters of meeting notes and
  always includes the newest and oldest meetings.
- Scribe 0.8.3 turns on faster speaker separation (CoreML) by default and
  downloads its models on first use, with a slower no-download option.
- Every Bedrock call in the server now runs through Pydantic AI agents:
  meetings, matching, enrichment, discrepancies and the website lead tools.
  Each validates its schema and returns typed results. Meeting summaries
  also retry once when a gist or note breaks the length rules.

## 2026-11-07

### Added

- Scribe shows who said each line. Your lines carry your name. Other
  voices are separated on the Mac after the meeting. A person you name once
  is recognised in later meetings. Voice fingerprints stay on the Mac, and
  pushed meetings now send speaker names instead of "Participant".

## 2026-11-06

### Added

- The interactions engine reads each team mailbox's Gmail and Calendar into
  PostgreSQL (AZM-159). It stores headers, subjects, and event details for 12
  months, never message bodies. It links addresses to Persons and
  Organizations. It is off by default (`INTERACTIONS_ENABLED`) and writes
  nothing to Attio yet.
- Google access is its own module, `google_workspace`, so other features can
  reuse it. It needs one service-account key, `GOOGLE_SERVICE_ACCOUNT_JSON`,
  and a Workspace admin's read-only delegation. The Google access runbook
  covers setup, rotation, and revocation.

### Changed

- The platform architecture diagram adds Google Workspace. Its page was
  regenerated, so it also shows PostHog and the website's analytics link,
  which the old page lacked.

## 2026-11-05

### Added

- Organizations and Person have 11 new interaction fields in Attio and
  Postgres (AZM-159). They cover first, next, email and calendar interaction
  dates. They also cover the last interaction's channel, subject and owner,
  and the strongest connection user. The webhook and nightly sync mirror
  them. Nothing writes them yet; the interactions engine will.
- Postgres has three tables for the interactions engine (AZM-159):
  `interactions`, `interaction_participants` and `mailbox_sync_cursors`. They
  hold email and meeting metadata, never bodies. Nothing writes them yet.

### Fixed

- The Toolkit no longer stalls when someone downloads a large report PDF. On
  2026-11-03 one download of the 70-page padel report starved the server for
  about an hour. Nothing restarted it or paged anyone.
  A report's PDF is now printed once, when it is published, and stored in
  Sanity. The download button only sends the reader to that file.
  Reports published earlier need one run of
  `server/app/modules/lead_magnets/scripts/backfill_report_pdfs.py`. Until then their download shows
  "PDF not ready".
- A host watchdog now probes `/health` through Caddy every 30 seconds. After
  three misses it restarts the stack. After ten in a row (about five minutes) it reboots the host.
  The Toolkit container is capped at 1.2 GB of memory, and a stuck browser is
  stopped after 10 seconds. Two new alarms report watchdog recoveries and a
  silent app log.
- Webflow pages should load `embed.js` with `async`, so a Toolkit outage
  can't slow the site. See `server/app/modules/lead_magnets/DEPLOYMENT.md`.

## 2026-11-04

### Changed

- Match reasoning is shorter. The pitch, risks and comparison come back as
  bullets, shown as lists in the web app and in View Full Analysis.
  Requirement extraction or reasoning output with tool-call markup inside a
  text field is retried once instead of being saved.

### Added

- Approving a seller found outside the CRM in the web app runs full research
  on it in the page. It shows proposed fields with confidence, source and
  reasoning, plus LinkedIn job changes and posts. Advisors save the fields they tick to
  Attio, as `/edit-seller` would, or skip; either is final. A field filled in
  since the research ran is never overwritten. Web approvals no longer post
  this research to Slack, and `WEB_REVIEW_CHANNEL_ID` is gone.

### Changed

- The web find-match app uses the Wusool Capital logo as its mark and tab
  icon, with Geist for text and Libre Baskerville for titles.

### Fixed

- **Sign out** in the web app signs out someone who signed in with Slack. It
  used to clear the session but leave the page showing them as signed in.
- A web approval that fails stays on screen with its error. The page used to
  jump to the next seller and back, so the approval looked undone without a
  reason. The Toolkit log now records why, as it does for Slack.

## 2026-11-03

### Added

- A web version of find-match at `/app` on the Toolkit host. One page walks
  through the run in order (buyer, profile check, matching, shortlist,
  discovery, export) with a steps bar at the top. The app uses the Wusool
  Capital palette.

  The run page shows the shortlist as a ranked list beside the selected
  seller's reasoning, with every score plotted against the discovery
  threshold. After each decision the next seller waiting for review opens.
  Advisors approve or reject each seller and choose between an existing Attio
  deal and a new one. They download the shortlist as CSV with the columns
  picked in Settings (Business by default).

  Any finished run can search outside the CRM, not only one with low scores.
  Runs show Slack's full analysis: the buyer's mandate and each seller's
  criteria. Sellers found outside the CRM show what enrichment found, and
  approving one posts full research to Slack. Advisors sign in with Slack, so
  web runs and decisions carry the same Slack user as `/find-match`.
- The home page banner's link wording ("Get the report →") is editable per
  report in Sanity, under **Banner button text**. Blank keeps "Get the
  report". No Webflow Designer edit is needed for a wording change.

## 2026-10-30

### Added

- An Insights article can be an exported HTML file shown as the whole page,
  with its own design, sidebar and live charts. The page's text still goes to
  Webflow for search engines. **Hide header and author details** leaves only
  the site navbar above it.

### Fixed

- Links in a report, live or static, open in a new tab. They used to show a
  blank page inside the report.
- Contents links inside a live report or whole-page article scroll to their
  section. They used to load the website inside the frame.
- A whole-page article no longer flashes its plain-text copy while the page
  loads. With the header hidden, the site navbar starts dark and turns
  translucent on scroll, as on other articles.
- Reports no longer cut off the bottom of each page on iPhones. Safari was
  enlarging the text until it overflowed the fixed-size pages.
- Reports and whole-page articles fit any screen width. Fixed-size pages
  shrink with a CSS transform, so images and text keep their proportions on
  iPhones. Readers pinch to zoom in. A whole-page article now sits above the
  phone browser's toolbar.
- Full-page images in a report, such as section covers, no longer show
  enlarged and cropped in Safari. Safari ignored their `height: 100%`, so the
  page now pins them to the page's height.
- Report code emails are less likely to land in spam. They come from
  `reports@wusoolcapital.com` with a plain-text part, and SES uses
  `mail.wusoolcapital.com` as its return address.
- Report code emails show "Wusool Capital" as the sender name instead of the
  bare address.

## 2026-10-29

### Added

- Reports and Insights articles can keep their charts and clicks. A report with
  **Keep it interactive** on opens as the live report after the form, and the
  free preview stays flat. An article shows still images for its charts, which
  turn live as the reader scrolls to them.

### Changed

- A report's pictures are now stored as Sanity images instead of inside the
  saved page, so large reports can be saved.

## 2026-10-25

### Added

- Session replay for the lead tools and reports, for visitors who accept
  tracking. It shows what the visitor types and sees, and records no network or
  console data. It stays off until the PostHog project setting is switched on.

## 2026-10-24

### Changed

- The "Reply to" button on every lead notification now opens a draft that is
  already written. It thanks the lead, asks for a short call, and links the
  booking calendar. The subject matches the confirmation the lead received.

## 2026-10-23

### Changed

- Lead notification emails now also go to tech@wusoolcapital.com, alongside
  Ramzy and Jules. This applies to all five lead tools in dev and prod.

## 2026-10-21

### Changed

- Replying to a lead notification now opens a draft addressed to the lead,
  so the whole conversation stays in one thread. This covers all five lead
  tools. The sender stays the platform address. The notice now lists every
  form field, links the lead's email, and has a "Reply to" button.
- Seller notices are titled "New Seller Lead - Company". Buyer notices are
  titled "New Buyer Lead - Name".
- A lead with a malformed email no longer breaks the run. The team notice
  goes out with a warning in the subject, and the visitor gets no
  confirmation.
- Lead emails no longer contain em dashes.

## 2026-10-20

### Added

- Report form submits, unlocks and views now go to PostHog, so the team can
  see who read which report and when without SQL. Nothing is sent until
  `LEAD_MAGNET_POSTHOG_API_KEY` is set in the Toolkit secret. A reader who
  declined tracking is counted anonymously, without name or email.
- The lead tools now report to PostHog too. It records when a visitor opens,
  starts, finishes or leaves a tool, and Book a Call clicks. Browser events
  are sent only after the visitor accepts tracking. They never include a form
  value. The Toolkit also counts every lead and every email Book a Call click.
  A visitor who declined is counted but never named. One who accepted is
  linked to their earlier page views by email.
- The Book a Call button in the emails now goes through the Toolkit, which
  redirects to the right calendar, once `LEAD_MAGNET_PUBLIC_BASE_URL` is set.
- A lead's first-touch campaign tags (`utm_source` and the like) are saved
  with the lead.
- Clicks on the consent banner's Accept and Decline are counted without
  identifying anyone, so the team can see the acceptance rate.
- The report gate now has a Privacy Policy checkbox, like the lead tools. The
  reader ticks it before a code is sent, and the tick is saved with the lead.

### Changed

- Every Slack form, in every module, now goes through one shared check
  before it opens. Numbers are written the way Slack accepts: "12.0"
  becomes "12". A number that can't be fixed is left blank instead of
  failing the whole form. This replaces the per-form fix from 2026-10-16.
  When Slack does reject a form, the log now names the exact field.
- The nightly Attio resync can no longer stop silently. A missing Toolkit
  instance now fails the run and alerts, unless production is deliberately
  set to run without one. A new heartbeat alarm alerts when no run has
  succeeded for 30 hours, which catches a disabled workflow or a schedule
  that never fires. The job now uses its own narrow AWS role instead of the
  deploy role.
- A Toolkit deploy that finds the server mid-replacement now fails instead of
  skipping database migrations and the app rollout while reporting success.
  Rerun it once the replacement finishes.
- The n8n dev and prod servers are retired and removed from the
  infrastructure. Deploys no longer apply or health-check n8n.

### Fixed

- Messages the bot sends while handling a command or button no longer
  expand link previews. Only messages sent outside a Slack request had
  previews turned off before.

## 2026-10-19

### Added

- Enrichment can now look at LinkedIn. After a proposal, the bot replies in
  its thread with the organization's recent LinkedIn posts. The company's
  LinkedIn page can also fill missing company details. People are not scraped.
  It uses Apify and is skipped without an `APIFY_API_TOKEN`.

  Each scan is saved in its own `linkedin_scans` table, plus signals and one
  activity entry, even when nothing is new or the scan fails. The entry names
  who ran it. A re-run shows only what is new. The thread reply always says
  how the scan went, including when it was skipped or failed. The signals
  table's buyer column is now called `org_attio_id`, since it also holds
  sellers.

### Changed

- Matching now shows the AI much more of each meeting summary. The limit is
  3,000 characters per meeting (was 600) and 12,000 per prompt (was 4,000). A long
  summary keeps its start and its end, where next steps usually sit, and
  marks the cut in the middle. Buyers with short notes get the same prompt
  as before.
- The activity log is now one history of what happens in the system. Each
  entry records who did what, to which record, and when, and links to the
  record that holds the detail. The audit and the reasoning are in
  `docs/internal/dev/ACTIVITIES_AUDIT.md`.
- Slack profile adds and edits, match runs and decisions, and deal stage changes
  are now recorded. So are meeting publish and delete, lead submissions, and Attio
  changes, including deletions.
- Slack profile commands also keep a record of failed and partial saves.
- New lead submissions no longer copy the visitor's answers onto the activity
  entry. The answers stay on the lead run.
- The activity log can no longer be edited or deleted: the database rejects any
  change to an existing entry.
- The database now keeps a log of incoming Attio events for 90 days, and the
  nightly sync records how its last run went.
- A new alarm fires when a history entry can't be written. History writes never
  block the change they describe, so the alarm is the only signal of a lost entry.
- Logs no longer include the details of a failed database write. Database errors
  are logged by type and constraint name only.

### Fixed

- A buyer or seller profile event that arrived before Attio's list showed the
  new entry no longer fails. It used to leave Attio and the database out of
  step until the nightly sync.

## 2026-10-18

### Changed

- The Toolkit now reads its secrets from AWS Secrets Manager each time it
  starts, locally and on the servers. The servers no longer keep a secrets
  file on disk, and developers no longer keep a `.env` file with secrets.
  A secret edit now takes effect when the app restarts, with no bootstrap
  re-run. Developers sign in with AWS and can read the dev secret only; the
  production secret is blocked for them.
- The Toolkit's own database login can now read and change data but not the
  schema. Schema changes run with a separate admin login. Only the deploy
  pipeline and admins can use it. A stray command from a laptop can no longer
  alter or wipe the shared dev database.

### Fixed

- The GitBook **Publish with Claude** steps now match the setup guide sent to
  staff: each person connects Sanity and uploads the skill themselves.

## 2026-10-16

### Fixed

- **Review & Save** on an enrichment proposal no longer fails with "Couldn't
  open the review form". Whole-number fields such as years active were sent
  to Slack as "12.0", which Slack rejects.
- Enrichment no longer proposes a fraction, "nan", or "inf" for a
  whole-number field. The review form leaves such a value blank instead of
  rounding it.
- The discovery, find-match, matching and enrich diagrams now match the
  current Toolkit. Discovery skips look-alikes and website mismatches, and
  the popup offers **Edit buyer**.

## 2026-10-15

### Changed

- `/find-match` now ranks on what the advisor typed. The core business ("asset
  manager") is required and modifiers ("AI") only rank higher. Sellers with no
  sector data are no longer shown as matches. When no CRM seller fits, the
  result says so and starts a Google Maps search for the real request.
- The **Anything specific about this search?** text now outranks the stored buyer
  sector and geography. The buyer organization's own sector interests no longer
  count as requirements. Words such as "regional founders" no longer count
  against sellers, and the Google Maps search no longer repeats the region.
- The `wusool-content` skill now talks to staff in plain words: no field
  names or jargon, problems first, and check details kept in `checks.md`.
  It still gives full answers when the content needs them.
- Discovery no longer matches a lead to an existing company over a shared
  generic word, such as "Intelligence" or "GmbH". A lead with a similar name
  is now skipped and counted. It no longer gets an **Add as seller** button
  or uses up one of the five slots.
- The discrepancy-check diagram and docs now match the current logic. Only
  an empty note skips the AI, and EV and revenue amounts are grounded too.
- The "From your note" list now also shows an EV ceiling, revenue,
  exclusions, seller status, and modifiers, because the match applies them. A
  note is read even when the buyer has nothing that could conflict.
- The echo of how a note was read now starts "From your note:". It lists
  each part on its own line, so sectors, countries, and ticket sizes are
  easy to tell apart.
- Seller discovery now writes up to five sellers per search. A lead whose
  website doesn't match Google Maps is skipped instead of getting a **Website
  check** message, and the next lead takes its slot.
- `/enrich-buyer` now asks for the organization first, then the vertical, the
  same way `/edit-buyer` does. A buyer with one vertical skips that step.
- When `/find-match` finds missing buyer details, its "Before we match" popup
  shows an **Edit buyer** button. It opens the edit form with only the empty
  fields, so you can fill them in without leaving Slack.
- While that form saves, the popup hides **Run anyway**. When the save ends, it
  checks the buyer again, so a quick click can't match on the old profile.
- Links in bot messages no longer expand into large previews, so cards
  stay short.
- After a **Review & Save** from `/enrich-seller` or `/enrich-buyer` is saved,
  the proposal's button becomes "✅ ADDED by" the person who saved it, like a
  website-check card.

### Added

- A `wusool-content` Claude skill creates and publishes reports and Insights
  articles from a normal Claude chat, so staff don't need the Studio. It
  checks the content against what the site renders and publishes only on
  approval. See [Publish with Claude](gitbook/user-guide/publish-in-sanity.md#publish-with-claude).
- A report's HTML can be uploaded as a file (**Report HTML file**) instead
  of pasted. The server downloads it from Sanity before rendering.
- Before an Insights draft, the skill scores whether the piece is worth
  publishing as a blog article and checks for overlap with existing articles.
- Insights articles can be credited to **Wusool Capital** as the author,
  with the brand mark and company LinkedIn page. The Team page filters
  this item out, so it does not appear as a team member.

## 2026-10-13

### Changed

- A website-check card's **Review & Save** button becomes "✅ ADDED by"
  the person who saved the seller, so a reviewed lead no longer looks open.
- `/find-match` candidates no longer end with a "Run `/enrich-seller …`"
  hint.
- A seller rejected in `/find-match` is no longer suggested again for that
  buyer and vertical. Other buyers still see it.
- The "Added seller profile" confirmation no longer ends with a
  "Run `/enrich-seller …`" hint.

### Fixed

- Discovered leads now keep their Google place ID. Without it, the
  **Review & Save** button never changed after a save, and place-ID
  deduplication never ran.
- Toolkit deploys now remove old Docker images after rollout. They had
  filled the dev disk, so a deploy failed before migrating.

## 2026-10-11

### Changed

- The Sanity Studio shows the Wusool Capital logo as its navbar icon and
  favicon.

## 2026-10-10

### Changed

- Editors control more from the Sanity Studio:
  - The rich text editor gained headings 5 and 6, underline, strikethrough,
    code, superscript and subscript. Links can open in a new tab.
  - Reports gained their own SEO title, description and share title.
  - Each report sets how much is free: a number of pages for pasted HTML, or
    a locked share for rich text.
  - Insights articles can be pinned to the top of `/insights` from the
    Studio. With nothing pinned, the newest article shows there.
  - Reports keep only the home page banner pin. The top of `/reports`
    always shows the newest report.
  - Studio fields are grouped into Content, SEO and Publishing tabs.
- The client GitBook was reviewed end to end and checked against the code.
  User guides were rewritten for non-technical staff and reader-tested. They
  gained a Glossary and a "Publish in Sanity" guide. The Technical section is
  split into one page per Toolkit module and per lead tool. The discrepancy
  check and seller discovery have in-depth pages. The Operations pages
  now give the real deploy and rollback steps, every alarm, what isn't
  alarmed, and backup coverage.
- Release notes for 15 September to 10 October were added, grouped by
  product, and the September notes were rewritten in plain terms.
- Diagrams were redrawn in Wusool's brand colors, with editable sources in
  `docs/internal/diagrams/`. The interactive architecture diagram was rebuilt
  with SES, the Scribe update feed, Google Places, and account security
  monitoring.

### Removed

- Duplicate GitBook folders left by an earlier export, and an empty export
  under `docs/untitled/`.

## 2026-10-08

### Changed

- On larger screens, reports exported as A4 pages now show each page as a
  separate sheet on a grey background, as in a PDF viewer. Phones and the
  PDF download are unchanged. A published report picks this up the next
  time an editor changes and republishes it in Sanity.

## 2026-10-07

### Added

- The home page has an announcement bar for one report: "Just released:
  {title}. Get the playbook →". Editors choose the report with the new
  **Pin to home page banner** box in the Sanity Studio. Visitors can close
  the bar, and it returns when a different report is pinned.
- Insights reports have moved to their own Reports collection on Webflow,
  with a `/reports` listing and `/reports/<slug>` pages. Unlocked readers
  can download the full report as a PDF. The moved report's old
  `/insights` link redirects to its new page.
- Insights articles can now be written in the Sanity Studio, with a rich
  text editor or pasted HTML, and publish straight to `/insights`. Reports
  can also be written in the rich text editor; readers see about the first
  quarter before the form.
  Hand-written Webflow articles are never overwritten.

### Changed

- The **Pin to top of /reports** box now always matches the site. Pinning a
  report unticks the one that had the pin, in the Studio too. A failed or
  repeated publish no longer loses or steals the pin.
- Readers now confirm their email before a report opens. The form emails a
  6-digit code, and the report and PDF unlock once the reader enters it.
  Only confirmed readers are added to Attio. Readers who already unlocked a
  report keep their access.

- The organization field on the report form is now optional. A reader who
  leaves it blank is added to Attio as a person only.

- Locked insights reports now show only the first page to a new reader,
  down from the first quarter. Each live report must be republished in
  Sanity once to pick this up.

## 2026-10-06

### Fixed

- Republishing an insights report whose card had been unpublished now puts
  the card back on `/insights`. Before, Webflow rejected the update and the
  card stayed hidden.
- The featured slot on `/insights` is never left empty. Unticking,
  unpublishing or deleting the pinned report pins the newest live card.
  A failed card update no longer unpins the current featured article.

### Added

- Insights reports can carry an end-of-page button. Editors set its text and
  link in the Studio, and the sync copies them to the Webflow card.
- Scribe desktop's menu-bar icon shows a red dot while recording and an
  amber dot while recording is paused.

### Changed

- Scribe desktop opens the meeting as soon as a stopped recording is saved,
  so you can review, edit or summarize the transcript right away. This
  covers the Stop button, the menu-bar item, the pill's "Stop now" and
  auto-stop when a meeting ends. Auto-stop used to open the home page
  instead. Scribe also comes to the front when the meeting opens.
- The "Before we match" popup and `/check-buyer` now list note conflicts
  and missing profile fields under separate headings. Each item names the
  `/edit-buyer` field to fill in.

## 2026-10-05

### Added

- Insights reports can be published behind a lead gate. The business writes
  a report in the new Wusool Reports Studio (Sanity) and publishes it. Its
  `/insights` card is then created automatically in Webflow.
  - Readers see the first quarter of the report, then a short name, email
    and organisation form. The full report opens in place without a reload.
  - Each reader becomes an organisation and a person in Attio, with no role
    and no deal, plus an interaction row. Returning readers skip the form.
  - Ticking "Pin to top of /insights" makes a report the featured card and
    unpins the previous one.
  - Existing hand-written articles stay open.
  - Reports exported as self-unpacking pages, which build themselves with
    JavaScript, are drawn once in headless Chromium on publish and served
    as static HTML. This makes them splittable, and on phones they shrink
    to fit. The toolkit image grows by about 590 MB.

## 2026-10-04

### Added

- Scribe has a changelog page in the GitBook docs listing what changed in
  each version. The menu-bar "View Changelog" item and a "View full
  changelog" link in the update dialog open it in your browser.
- Scribe desktop has an "Open at Login" setting under Recording, on by
  default. Scribe starts in the menu bar when you log in, without opening its
  window, so it is already running for your meetings. Existing users get it
  switched on the first time they run this version, and macOS shows a
  "Background Items Added" notice. Turning the setting off sticks.
- Scribe desktop meetings that belong to a folder have a back button at the
  top that returns to that folder's meeting list. It always goes to the
  meeting's own folder, never to another one you visited earlier.

### Changed

- Sellers found via Google Maps after `/find-match` are saved automatically
  only when Diffbot or People Data Labs matched the same website as Google
  Maps.
- When the websites don't match, nothing is saved. A "Website check" message
  shows both websites and the proposed values. Its **Review & Save** button
  opens the prefilled add-seller form and keeps working after a restart.
- For 30 days, later searches skip a lead that is already waiting for review.
  Websites on Instagram, Facebook, Google Sites, Salla, Zid, Shopify and
  similar platforms count as "no website". A reviewed seller keeps its Google
  Maps place id, so the next search skips it.
- Scribe desktop's "Processing recording" and "Finalizing transcription"
  messages now look the same after you stop a meeting. They also sit in the
  same spot instead of jumping between two styles.
- `/find-match` now always opens a popup after you confirm the buyer, listing
  any missing or conflicting buyer details. The match only starts when you
  click **Run anyway**. Before, missing details were posted as a channel note
  while the match ran, and conflicts paused it behind buttons in the channel.
  If the check itself fails, the popup says so rather than showing an
  all-clear.
- `/find-match` and `/check-buyer` now understand everyday wording in your
  note, such as "pharma tech only, UAE, $5-15M ticket". Each problem gets one
  plain sentence, for example "Heads up: Cursor's profile says vertical is
  Pharma, but you said Garage."
- An amount in your note only counts as a ticket size when you label it as a
  ticket, check size, investment or deal size.
- Open-ended amounts such as "at least $2M ticket" or "EBITDA $1-3M" only
  conflict when they can't overlap the buyer's range.
- A sector that fits several profile options, such as "clinics", only
  conflicts when none of them match. Anything you exclude, such as "no
  pharma", is not checked.
- A region you name is flagged only when it can't overlap the buyer's, for
  example GCC against a Europe-only buyer. Before, region conflicts were never
  raised.
- If your note can't be read, the message lists what's missing and says the
  note couldn't be checked. It never reports that nothing conflicts. An empty
  note is checked instantly.
- A buyer's target regions and target countries now count together. Geography
  is reported missing only when both are empty. A country you name, such as
  "UAE", is flagged only when the buyer's regions and countries don't cover
  it. Before, a buyer with only target countries was never checked.
- The `/find-match` and `/check-buyer` messages now end with how your note
  was read, so a misread is easy to spot. For example: "Read your note as:
  Pharmaceuticals / Biotech · United Arab Emirates".
- EBITDA is reported missing only when both the floor and the ceiling are
  empty.

### Fixed

- `/find-match` matches a buyer's regions and countries together. A GCC buyer
  now matches a seller tagged "UAE" or "KSA". A buyer targeting GCC plus Egypt
  keeps sellers from either. Before, each geography had to match on its own,
  and region names never matched a seller's country.
- A region you name in your `/find-match` note that can't be listed country by
  country, such as Europe, no longer drops almost every seller.
- Google Maps seller search after `/find-match` covers every target region and
  country, not just the first.
- Country names written differently across the CRM, such as Turkey and
  Türkiye or Hong Kong and Hong Kong SAR, now match each other.
- `/check-buyer` shows an error in its popup if the buyer search fails,
  instead of staying on the loading screen.
- Sellers found via Google Maps after `/find-match` are numbered from 1 in
  their own message, instead of continuing on from the CRM shortlist.

## 2026-10-03

### Added

- Scribe desktop has more transcript editing controls before you summarize.
  Select lines with the checkboxes (Shift-click for a range), then delete or
  merge them. Right-click a line to delete everything before it, which clears
  small talk in one step, or to split it. Find & replace fixes a misheard
  name across the whole transcript. Undo and redo (Cmd+Z, Cmd+Shift+Z) cover
  every change. Deleted lines are removed from what Summarize sends. A
  "Proofread" button for AI spelling suggestions shows as "Coming soon".
- New `POST /desktop/transcripts/corrections` endpoint suggests fixes for
  speech-to-text errors (misheard words, company names, punctuation and
  casing) in Scribe desktop transcripts. It never rephrases or removes filler
  words, and nothing is saved on the server.
- Scribe desktop stops recording automatically when a meeting ends. Once the
  meeting app or browser releases the microphone, a pill counts down 15
  seconds, with "Keep" and "Stop now" buttons, then stops. It never
  triggers for recordings where no meeting app was seen. Settings has a
  toggle to turn auto-stop off, in which case nothing appears and recording
  continues until it is stopped manually. Record and Stop now on the
  popups open Scribe's home page, so no extra click is needed.

### Changed

- Scribe desktop now shows the hand cursor on every clickable control,
  including menu and dropdown items. Disabled controls and the read-only
  transcript timestamps keep the normal arrow.
- Scribe desktop's notification popups no longer bring Scribe forward when you
  press the X on "Start recording?" or "Keep" on the meeting-ended countdown.
  They now only close the popup, and your meeting app keeps focus.
- Scribe desktop's start-recording buttons now react the instant they are
  clicked. A spinner shows while the transcription model is checked and
  capture starts. A blocked or failed start puts the button back.
- Scribe desktop's sidebar shows folder names on one line in a smaller size,
  and scrolls long names sideways on hover instead of wrapping. The folder
  page header keeps its meeting and selected counts on one line.

### Fixed

- Scribe desktop folder pages no longer carry selections over from another
  folder, which could delete meetings from the folder you had just left. The
  sidebar also stops highlighting the last opened meeting once you leave it.
- Scribe's meeting popup close button now works on the first click and is
  visible without hovering. The popups no longer show an oversized
  background rectangle behind the card. Both popups now share a refreshed
  card design with the WusoolScribe logo. On macOS they now behave like
  system notifications. Hover and the pointer cursor work, and a click gives
  immediate feedback without pulling focus from the meeting app.

## 2026-10-01

### Fixed

- Back on the first readiness question returns to the welcome screen. It
  previously left a blank page with only the logo.
- A valuation with too little description to identify the business keeps
  the visitor's sector. It no longer shows a confusing "Sector
  reclassified" note or applies the analyst's guessed assumptions.

### Changed

- The valuation tool shows a preliminary valuation after the 10-second
  loading screen, then refines it in place when the analysis lands. A badge
  marks it Preliminary, then Done. Previously results waited for the
  analysis.
- The readiness and valuation tools have a new design: Inter type, a warm
  off-white page and card-style questions. Readiness scores now use shades
  of blue rather than green, amber and red.
- The valuation tool now acts on the analyst's judgement of the business.
  When the auto-assigned sector tag is a poor fit, it uses the analyst's
  growth assumptions, discounts and deal-matching terms. The page flags the
  reclassification.
- The valuation recorded in Attio now uses the same refined inputs. The lead
  is recorded once the analysis finishes, not when the form is submitted.
- Valuation adds a Childcare & Early Education sector. DCF margins now
  mean-revert. The DCF report has an editable illiquidity discount and
  warnings for a dominant terminal value and an implausibly high margin.

## 2026-09-30

### Changed

- A Buyer Network submission now creates one buyer role for each sector the
  buyer ticks, so matching can narrow on each one. Its sectors are no longer
  written to the organisation. A repeat submission updates the roles for
  sectors it already has and adds the new ones. An update replaces the
  role's multi-select answers, such as geography, rather than adding to them.
- Valuation, benchmark and readiness now record the seller's sector on its
  seller role, so matching no longer relies only on the organisation's. A
  resubmission with a new sector replaces the old one.
- `tool_runs.buyer_role_entry_ids` lists every buyer role a submission made.

## 2026-09-29

### Added

- Seller discovery now creates sellers instead of only suggesting them. Each
  search looks at up to 20 Google Maps results. It skips any already in the
  CRM by Google place id or website, and adds the first five new ones.
- Each new seller is filled in with basic company data, then saved to Attio
  and the database. It is posted under the match results with Approve and
  Reject buttons. Approving opens a Qualified deal, as for any other match.
  It also posts the full enrichment proposal, with web research, for review.
- A result that only has a similar name to a company already in the CRM is not
  created. It is posted separately with an "Add as seller" button, so a person
  decides.
- Discovery is capped at 10 searches per buyer per day, so a loop can't fill
  the CRM. The count resets when the service restarts.
- Company lookups now pass the website to Diffbot and People Data Labs, and
  report a rate-limit response instead of treating it as "no data".

- `/add-buyer` and `/edit-buyer` now ask for the vertical in a step of its
  own, before the field form. Pick a vertical the organization already has a
  role for to edit it, or an unused one to create a new role. An
  organization can now hold one buyer role per vertical, so `/add-buyer` no
  longer stops at an organization that already has a buyer role. `/edit-buyer`
  lists each organization once and edits the role's own Attio entry.
- Approving a match now creates a Qualified Buy-side deal in Attio and links
  it to the match. If Attio already has a deal for that buyer and seller, the
  approver is asked whether to promote it or create a new one. If the
  database write fails after Attio succeeds, the approver is told what was
  saved and the sync reconciles the rest.
- A new `/check-buyer <name>` command checks a buyer's stored criteria
  against the advisor's own typed context, on its own or before a match
  run. It flags a stored-criteria conflict (vertical, region, ticket size,
  or EBITDA) and notes anything required that's still missing.
- `/find-match` now runs the same check first. A conflict pauses the match
  behind "Run match anyway"/"Cancel" buttons; missing data alone doesn't —
  it's noted and the match proceeds.
- Organizations can now carry the Places id they were discovered from. A
  company already in the CRM must not be created a second time under a
  slightly different name. Names cannot decide that reliably. The id can.
- The id is unique only where it is set. Most organizations came from a form
  or the old CRM and have none, so a plain uniqueness rule would have allowed
  just one of them.
- Two indexes make the sector and geography narrowing run in the database.
  It previously filtered in Python after fetching every row.

### Changed

- Looking up an organization's active buyer or seller role no longer fails
  when a duplicate is active. It returns the newest. The shared Attio
  role-entry lookup can now be scoped to one buyer vertical.
- `/find-match` now narrows sellers in the database before scoring. It
  filters on the buyer role's vertical, target region and country, and EV
  ceiling. A pharma buyer is no longer scored against industrials sellers.
  Sellers with missing data still pass. The old 1,000-seller cap is gone.
- Sellers valued outside a buyer's cheque size are no longer removed. They
  stay in the pool with a low ticket-fit score. A cheque can buy a partial
  stake in a larger company.
- What the advisor types into the context box now outranks the CRM. Say
  "Egypt" for a buyer stored as US, and the search runs on Egypt. It replaces
  the stored geography or vertical, including in the database narrowing.
  A stated ticket size or EV cap replaces the stored one too. A bare amount
  with no label, such as "up to 10M", sets neither. The result message now
  says so. Explicit limits
  such as a 500K EBITDA floor can also remove sellers.
- "Run match anyway" now keeps the advisor's context. Before, it ran on the
  stored criteria alone. The context box is capped at 900 characters.
- The `client_type` scoring criterion is retired. It never matched anything.
  The CRM holds an engagement type where the scorer expected a customer type.

### Fixed

- A buyer's verticals can no longer be silently collapsed by a routine sync.
  The nightly resync ran against an older deployment on 28 September. It
  reconciled active roles per organization rather than per vertical. That
  switched off 639 of 913 live roles. No data was deleted. Only the active
  flag moved, and it has been restored.
- The same rule still exists in the PowerShell list sync, which was never
  taught about verticals. `sync-lists.ps1` now refuses buyer roles unless
  explicitly forced. The full sync skips them with a warning instead.

### Added

- A repair script restores a buyer's active roles, one per vertical. It
  applies the same rule as the deployed reconciler. Running it twice changes
  nothing, which is how the two are verified to agree.
- Meeting notes now attach to the organization, not to one arbitrary vertical.
  A note carries no signal saying which vertical it concerned. All 178 links
  were cleared. The note's company is unchanged.
- A reviewed script can purge soft-deleted rows from the mirror. It reports
  the approval history that would cascade away before anything is deleted.

### Changed

- The retired `target_geography` and `geographic_focus` attributes are
  archived on buyer roles. Every production buyer had already been converted
  to target region and target country.

## 2026-09-28

### Added

- Scribe desktop can now delete a meeting or a whole tag folder, and always
  removes its recording folder from disk. For a meeting already pushed to
  the server, an opt-in checkbox also soft-deletes the server's `meetings`
  row and deletes its Attio note.


## 2026-09-23

### Added

- Two migration steps now run at the end of a full CRM sync. The first gives a
  buyer one role per vertical, taken from its organization's sectors. A buyer
  hunting five industries becomes five roles. An advisor can then search one
  at a time. The second step fills a seller's own sector from its organization.
- Both steps are re-runnable. A buyer or seller that arrives later lands
  unclassified. The next sync grades it, so no one-off migration is needed.

### Changed

- A buyer's active role is now reconciled per (organization, target vertical),
  not per organization. A buyer hunting several verticals keeps one live role
  in each. Nothing changes visibly until the backfill runs: every role's
  vertical is still empty, which is a single group. Seller roles still
  reconcile per organization.

## 2026-09-18

### Added

- **Get Started** is now a selectable lead-magnet on an organization's
  `lead_source_detail`. The others are the Valuation Tool, M&A Readiness Tool,
  Buyer Form and GCC SME Benchmark. Like the Benchmark, the tool postdates the
  legacy workspace, so there is no historical data to backfill. It only needs
  somewhere for new leads to land.

## 2026-09-17

### Added

- The M&A Readiness Tool and Valuation Tool now unlock the full report a
  few seconds after the booking-CTA is clicked. The unlocked report can be
  saved as a PDF via browser print.
- The **Get Started** form now sends the same two SES emails the other four
  lead magnets do. A visitor gets a confirmation with a "Book a Call" link.
  The team gets an internal notice with the submitted figures and links back
  to the Attio organisation/deal. It had been left out of the email dispatch
  when that feature shipped, since Get Started didn't exist on `dev` yet.

### Changed

- The four lead magnets are Valuation Tool, M&A Readiness Tool, GCC SME
  Benchmark, and Buyer Form. None of them reject a repeat submission with
  `409 you have already completed this` any more.
- A visitor can resubmit any number of times, for any tool. Every
  genuinely new attempt gets its own permanent row and its own CRM
  activity entry. Nothing is ever lost or merged.
- Dedup at the organization/person level is unaffected. A repeat
  submission still updates the same Attio organization and person rather
  than creating a new one.
- An exact retried request — a network retry of the same submission, not
  a new visit — still reuses its original row instead of reprocessing.
  A visitor is never emailed twice, and the M&A Readiness Tool is never
  double-billed for its Bedrock call.

## 2026-09-16

### Added

- The four lead magnets (Valuation Tool, M&A Readiness Tool, GCC SME
  Benchmark, Buyer Form) now stamp `organizations.lead_source_detail`
  themselves, on every submission. The field existed since 2026-09-15, but
  nothing wrote it except the historical migration and manual Attio edits.
  If a company submits through more than one tool, the most recent tool
  wins — the same behavior as every other lead-magnet-supplied organization
  attribute.

### Fixed

- Organizations removed from Attio (soft-deleted, `removed_at` set) could
  still surface. A new lead-magnet submission could dedupe-match and reattach
  itself to a removed org's old record instead of creating a fresh one. The
  matching engine's candidate pool for `/find-match` could still include
  sellers on a removed organization. It could also include seller roles
  superseded by a newer submission (`is_active = false`). The org-name search
  behind `/edit-seller`, `/edit-buyer` and `/find-match`'s buyer resolution
  excluded superseded roles but not removed orgs. All four queries now
  exclude removed organizations.

## 2026-09-15

### Added

- Organizations now record **which lead-magnet a lead came in through** in a
  new `lead_source_detail` field on both Attio and Postgres. The options are
  the Valuation Tool, M&A Readiness Tool, Buyer Form and GCC SME Benchmark.
  The existing `lead_source` only ever said Inbound or Outbound. So "which
  leads came from the Valuation Tool?" could not be answered outside the
  legacy workspace.

  The tool name had never been lost in translation. The migration simply never
  read it, even though the mapping configuration had described carrying it
  across since the beginning. Where a company used two tools, the most recent
  one is recorded, and a genuinely ambiguous pair (identical timestamps) is
  reported rather than guessed at.

- Every lead-magnet submission (Valuation, M&A Readiness, GCC SME Benchmark,
  Buyer Network) now sends two emails via SES. The visitor gets a branded
  confirmation with a "Book a Call" link. The deal team gets an internal
  notice with the submitted details and links back to the Attio
  organisation/deal.

  Both are tracked and retried independently, so a failed send never re-sends
  an email that already landed. It also never risks the lead itself, because
  the Attio write is already durable by the time either email is attempted. A
  CloudWatch alarm now fires on the shared environment alert topic if a send
  permanently fails after SES's own retries are exhausted.

- A record deleted in Attio now disappears from Postgres for **all six**
  mirrored objects, not just two. Deals, notes, buyer roles and seller roles
  had no way to record a deletion at all. A deal deleted from the CRM stayed
  in Postgres indefinitely. Matching, reporting and Slack search kept
  counting and offering records nobody could see in Attio any more. The
  webhook now marks them removed within seconds, and a record re-created in
  Attio comes back live on its own.

  The removal is recoverable by design. Rows are marked, never erased. Their
  Postgres-side children (deal-stage history, generated documents, match
  results) are computed here and could not be rebuilt from Attio. Deletion
  stays authored in Attio only; there is still no way to delete a record from
  Slack or from Postgres.

### Fixed

- A person deleted in Attio and then re-created in it came back invisible.
  The deletion marker was never cleared on re-appearance. So the row was
  present but skipped by everything that filters out deleted records.

- Seller discovery's geography restriction silently produced wrong results
  for a buyer whose `target_geography` includes a multi-country region.
  Geocoding the bare string `"GCC-wide"` (or the raw `"GCC-wide, Global"`
  buyers actually carry) matched an unrelated US institution commonly
  abbreviated "GCC". It returned `status: OK` with no error, so the search was
  restricted to Glendale, CA instead of the Gulf states the buyer meant. It
  was traced live from a buyer with `target_geography: ["GCC-wide", "Global"]`
  returning only German sellers.

  Geocode results are now validated against Google's own place-type and
  partial-match signals before they're trusted. `target_geography`'s known
  multi-country regions (GCC, MENA) and explicit no-restriction terms (Global,
  Worldwide) now resolve from a fixed table. A single geocode call can't
  answer them correctly.

## 2026-09-14

### Added

- WusoolScribe desktop app: a "Send feedback" bug icon in the sidebar opens
  a form (category, message, optional contact). A new `POST /desktop/feedback`
  route on the `meetings` module durably records each submission in a new
  `feedback_submissions` table. It also emails the team on a best-effort basis
  via AWS SES (`notifications` module). No email credential ships in the
  desktop binary. A submission is never lost even if SES delivery fails.
- Every lead-magnet submission now creates an Attio deal at stage
  **Inbound**. A new lead lands in the pipeline instead of waiting to be
  keyed in by hand. There is one deal per organisation: a company that runs
  two tools is one lead. A deal an advisor has already advanced is never
  dragged back to Inbound. Each deal is assigned to an advisor on creation. A
  configured fallback keeps the write from silently stopping if that advisor
  leaves the workspace.
- The site's **Get Started** form is now served by the platform instead of
  Tally, as the fifth lead-magnet tool. A submission records the lead before
  anything else can fail. It then writes the company, the contact, and the
  seller's own figures — revenue, EBITDA, years in business, and sell
  timeline — to the CRM. It embeds as a modal, so the existing button opens
  it in place and the page's URL never changes. The visitor now sees a
  confirmation instead of the form silently vanishing.

### Changed

- Replaced `discovery`'s Firecrawl Google Maps scrape with Google's Places
  API (New) and Geocoding API. Seller leads now carry a real place link
  (`googleMapsUri`) instead of one recovered by regex-matching scraped
  links. A buyer's geography is enforced against each result's country,
  rather than only appearing as words in the search query.

### Fixed

- Buyer requirement extraction now sees a buyer's `target_geography`,
  `ebitda_ceiling`, and several other already-structured `buyer_roles`/
  `organizations` fields. They had been silently dropped between the database
  row and the Bedrock prompt. A buyer with a real, populated
  `target_geography` (e.g. "GCC-wide, Global") could still trigger a fully
  unrestricted seller-discovery search. Nothing ever told the extraction step
  it existed.

  It was traced live from a UK-HQ'd buyer's search surfacing Frankfurt/Cologne
  results with no geography signal anywhere in the query. This also fixes a
  buyer with no free-text investment strategy/notes on file. The prompt used
  to show the literal placeholder `Unknown` for a blank field. The model would
  sometimes echo it back as if it were real buyer data (a search for "Unknown
  companies").
- A visitor who retried a lead-magnet form after a dropped network response
  was told they had already completed it. Each click generated a new
  submission id, so the retry looked like a second visit rather than the same
  one. The id is now fixed for the life of the page, which the Buyer Network
  and M&A Readiness forms could both hit.
- A stale lead-magnet submission stuck in the retry queue could abort the
  entire sweep instead of just itself. That could roll back every other lead
  the same pass had already finished. The write contract promises a failure
  "never" escapes the retry step. That wasn't quite true for the Buyer
  Network's target geography, which has been live since it shipped.

## 2026-09-13

### Added

- A failed nightly Attio resync now raises an alert on the environment alert
  topic instead of being visible only in the Actions tab.
- Added a Vale quality gate for the client GitBook, including terminology,
  readability, structure, and page-length rules.
- Added a contributor-facing documentation style guide.

### Changed

- Reorganized the GitBook around consolidated product guides, technical
  references, and operational handover runbooks.
- Added text-based, end-to-end examples with expected results and recovery
  guidance across every product guide.
- Added compact Mermaid flow diagrams for the Toolkit's matching, editing,
  adding, and enrichment workflows.
- Condensed the changelog into milestone summaries; commit-level detail remains
  available in Git history.

### Fixed

- Restored the nightly Attio-to-PostgreSQL full resync, which had failed every
  night from 2026-09-03 to 2026-09-12. Production PostgreSQL relied on the
  real-time webhook alone for that period and should be reconciled against
  Attio.
- Every embedded lead-magnet tool was cut off partway down the form with no
  way to scroll to the rest. This lost any visitor who had not already
  finished.

  The embedded page measured its height from a value that, inside an iframe,
  can never report less than the iframe already was. So the iframe never grew
  past its placeholder. The loader then set `scrolling="no"`, which turned the
  clipped remainder into unreachable content rather than a scrollbar. Height
  is now measured from the page body. The embed carries no fixed dimensions
  at any screen size, and it clears the fixed height the marketing site puts
  on its embed containers.
- The four tools now use the marketing site's DM Sans rather than Inter and
  JetBrains Mono. The Valuation tool in particular was rendering in the
  browser's default serif, with form fields overflowing their card. A stray
  `<style>` tag at the top of its stylesheet made the browser discard the rule
  carrying both its font and its box-sizing reset.
- The Valuation form's paired fields no longer stay side by side on a phone —
  inline styles were overriding the small-screen breakpoint.
- Corrected `/toolkit-status` to report the deployed development or production
  environment instead of falling back to `development` in production.
- Lead-magnet submissions (Valuation, M&A Readiness, GCC SME Benchmark, Buyer
  Network) now create or reuse an Attio person record for the visitor's
  email. A lead now lands attached to a CRM contact, not only an
  organization. Benchmark submissions also now carry their raw financial
  figures, consent flag, and funding stage through to Attio. M&A
  Readiness's country now reaches the organization record.
- The GCC SME Benchmark form's optional mobile number field was silently
  dropped before it ever reached the server. Its own submit script never
  read the field into the request. It is now carried through to the
  visitor's Attio person record.
- The Valuation tool computed revenue and profit before tax at the
  visitor's last funding raise client-side and showed them back to the
  visitor. They were never included in the lead submission. They now reach
  `tool_runs.payload`.

## 2026-09-12

This release period is summarized in
[September 2026 deliverables](gitbook/release-notes/september-2026.md).

### Added

- Delivered Wusool Toolkit as one Slack application for matching, buyer and
  seller profile management, enrichment, discovery, status, and help.
- Added structured company-data enrichment through Diffbot and People Data
  Labs, with Firecrawl and Bedrock fallback research.
- Added WusoolScribe transcript submission, server-side summarization, Attio
  note creation, status synchronization, and signed desktop updates.
- Added Valuation, M&A Readiness, GCC SME Benchmark, and Buyer Network tools
  to the shared Toolkit backend.
- Added Auto Scaling Group recovery, external reachability monitoring, and
  Slack-routed infrastructure alerts for Toolkit.

### Changed

- Consolidated duplicated background-task, idempotency, organization lookup,
  Bedrock retry, and database utilities across server modules.
- Improved matching requirements, confidence reporting, geography handling,
  and public seller discovery.
- Converted profile country and region fields to controlled multi-selects
  while preserving unsupported stored values safely.
- Improved the Attio full-resync pipeline with batched reads and writes and
  end-of-run consistency validation.

### Fixed

- Corrected Firecrawl response parsing that discarded enrichment and
  lead-tool search results.
- Corrected Google Maps discovery queries and direct place links.
- Prevented unsupported multi-select values from being cleared during an
  unrelated profile edit.
- Fixed Slack formatting, enrichment review, provider-data validation, test
  isolation, and Scribe release and push reliability issues.

## 2026-09-08

### Added

- Introduced the client-facing GitBook with user, technical, handover, and
  WusoolScribe documentation.

## 2026-09-07

### Added

- Migrated the four website lead tools into the AWS-hosted backend with a
  durable submission ledger, idempotency, retry sweeper, and Attio writes.
- Added modular-monolith boundaries and architecture checks across the server.

### Changed

- Replaced legacy mandate terminology and fields with the Deal model.
- Standardized buyer, seller, and deal currency fields on USD.

## 2026-09-05

### Added

- Added the meetings module and moved WusoolScribe summarization into the
  Wusool backend, removing the separate hosted summarization dependency.

## 2026-08-31

### Changed

- Renamed the `people` table to `person` and aligned Attio webhook and nightly
  synchronization mappings with the live SOURCE workspace.

## 2026-08-18

### Added

- Established Alembic migrations as the PostgreSQL schema authority and added
  migration consistency checks to CI and deployment.
- Added signed Attio webhooks, nightly full synchronization, and automatic
  webhook pause and resume around bulk migrations.

## 2026-08-16

### Added

- Added branch-based continuous deployment using GitHub OIDC, immutable image
  digests, ordered OpenTofu applies, migrations, and health checks.
- Established separate development and production AWS environments with their
  own networks, n8n instances, databases, secrets, and deployment state.

### Changed

- Consolidated infrastructure into reusable OpenTofu stacks parameterized by
  environment configuration.

## 2026-08

### Added

- Provisioned AWS Bedrock model access for matching and summarization.
- Added n8n invitation and password-reset email through AWS SES.
- Added the initial WusoolScribe database and networking integration.
