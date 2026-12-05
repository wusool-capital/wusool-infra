# ddl_commands

`/edit-seller`, `/edit-buyer` — edit buyer/seller profiles (and, for fields
the operator picks, their organization) in SOURCE Attio first, then
`wusool_crm` Postgres. `/add-seller`, `/add-buyer` — the same Attio-first
principle for creates: search for an existing organization first, attach
the new role to it, or create a brand new organization if nothing matched.

`/remove-seller`/`/remove-buyer` don't exist — built and then deliberately
reverted (see "History" below).

`/find-match`'s "Before we match" popup can open an edit form from here
(`edit_buyer_from_gate`). The form carries a `gate_token` (`api/slack/views/gate_ref.py`),
and saving calls `EditGatePort` (`application/ports/edit_gate.py`) before and after the
write, so the popup's owner can lock "Run anyway" and refresh it. `main.py` wires
`configure_edit_gate_port(MatchingEngineEditGate())`; this module never imports
`matching_engine`.

Not independently deployed — `server/main.py` merges this module's Slack
handlers with `matching_engine`'s onto one `AsyncApp`. `bootstrap.py::create_app()`
here exists only for running this module standalone (its own test suite).

## Structure

_New to this codebase's layering? See [the modular monolith guide](../../../../docs/internal/dev/MODULAR_MONOLITH_GUIDE.md)._

```
ddl_commands/
  bootstrap.py       # composition root — build_* factories, standalone create_app()
  config.py          # Settings (pydantic-settings)
  application/       # base.py (ServiceBase) + buyers.py/sellers.py (BuyerService/
                       # SellerService mixins) + service.py (DdlCommandsService facade,
                       # composes both by multiple inheritance) + application/ports/
                       # Protocols. No domain/ layer — every consumer works with
                       # app.models ORM rows directly. attio_sync.py's webhook
                       # dispatcher stays outside the facade — a stateless per-event
                       # dispatcher, not a service with dependencies injected once.
  persistence/       # SQLAlchemy repositories, Unit-of-Work, attio_sync writeback,
                       # core_projection.py (Attio params -> core records, dual write)
  providers/attio/   # write_payload.py — this module's own field-to-Attio-payload mapping
                       # (the vendor client/helpers themselves live in app.modules.attio)
  providers/crm/     # role_writer_adapter.py — the RoleWriterPort crm calls, wired in main.py
  api/                # router.py (aggregates health.py + attio_sync.py's routers),
                       # Slack handlers, dependencies.py, headless writes
                       # (seller_write.py, buyer_write.py, *_edit.py) and bulk
                       # upload (bulk_upload.py, bulk_store.py, bulk_file.py,
                       # bulk_columns.py, bulk_report.py)
  scripts/            # attio_sync_full_resync.py — standalone nightly batch job;
                       # core_gap_report.py — public vs core comparison, run at its end;
                       # core_backfill.py — one-off public → core backfill (AZM-184)
  tests/
```

`__init__.py` exports one read-only lookup for other modules: `list_live_person_emails`,
which returns a `PersonEmails` (id, emails, organization) for each live Person. `interactions`
uses it to match mail to People. This module writes the `person` mirror, so the read lives here.
It also exports the find, add, edit and bulk-upload calls the `mcp` module makes
(see "One record from a flat field map" below); `mcp` imports nothing deeper.

Organization persistence (search, CRUD) lives in the `app.modules.organizations`
peer module, shared with `matching_engine`. Attio's vendor client, webhook
types, and value-extraction helpers live in the `app.modules.attio` peer
module — this module reaches into `attio.providers`/`attio.domain` directly
(a documented full-access exception, same as `utilities`) for anything
beyond the `AttioClientProtocol` Port.

## The edit flow

1. `/edit-seller <name>` / `/edit-buyer <name>` — fuzzy search, disambiguation
   modal (one option per organization for buyers).
   1a. **Buyers only — vertical step** (`buyer_vertical_selection.py`): a buyer
   holds one role per vertical, so the operator picks an existing role to edit
   or an unused vertical to create. An organization with no buyer role at all
   gets a pointer to `/add-buyer` instead. Picking an unused vertical here
   goes to the add form, exactly as in the add flow below.
2. **Field picker** — a modal listing every editable field, grouped
   "Organization" and "Seller/Buyer profile" (see `api/schemas.py`'s
   `FieldSpec`/`FieldKind` and `api/organizations.py`'s `ORGANIZATION_FIELDS`
   for the authoritative eligibility list — not every column is offered, see
   "Excluded fields" below).
3. **Edit form** — only the fields picked in step 2, pre-filled with current
   values.
4. **Submit** — writes to **SOURCE Attio first**, then Postgres, in the same
   request. If the Attio write fails before anything landed, nothing is
   written to Postgres. If a partial write already landed (e.g. org fields
   in Attio before a role-field write failed), the ephemeral message names
   exactly what already landed (`PartialWriteError` in
   `api/slack/handlers/actions.py`).

## The add flow

1. `/add-seller <org name>` / `/add-buyer <org name>` — fuzzy search against
   `organizations` directly. No match → straight to step 3 with a blank org.
2. **Organization selection** — shown only if the search found candidates:
   attach the new role to one, or create a new organization. For sellers,
   picking an org that already has the role (re-checked fresh) stops here
   with a pointer to `/edit-seller` instead.
   2a. **Buyers only — vertical step** (`buyer_vertical_selection.py`): shown
   for every buyer add, including a brand-new organization. An organization
   holds one active buyer role per vertical, so picking an existing role
   routes into the edit flow's field picker, and picking an unused vertical
   opens the add form with the vertical fixed. `target_vertical` is chosen
   here only — the add form and field picker leave it out, so a role can't be
   moved onto a vertical another role already holds.
3. **Add form** — every eligible field at once, all optional except a new
   organization's `name`. If similar orgs were found and the user still
   picks "create new", the form warns about the duplicate but doesn't block.
4. **Submit** — for a buyer on an existing organization, Postgres is first
   checked for an active role in the same vertical, before anything reaches
   Attio: Attio's newest-wins reconcile would demote the existing role if a
   duplicate entry landed there. Then writes to **SOURCE Attio first**
   (organization, if new, then the role entry), then Postgres in one
   transaction. If the role-entry
   write fails after the org-create succeeded, the org is *not* rolled
   back — the next `/add-*` attempt finds it via search.

### Headless seller edit (web research)

`api/seller_edit.py::write_seller_edit` is the Attio-first seller edit the
`/edit-seller` submission calls, kept out of the Slack handler so
`providers/matching_engine/seller_edit_adapter.py` can call it too. The
adapter implements `matching_engine.SellerEditPort` for saving web research:
it validates with `OrganizationUpdate`/`SellerUpdate`, refuses fields that
are no longer empty (research only proposes empty ones) and returns what
landed on a `PartialWriteError`. `server/main.py` wires it; the dependency
edge points `ddl_commands -> matching_engine`.

### Headless buyer edit

`api/buyer_edit.py::write_buyer_edit` is the Attio-first buyer edit the
`/edit-buyer` submission calls, kept out of the Slack handler so callers
outside Slack (MCP v1) can call it, as `write_seller_edit` already can. It
raises `BuyerNotFoundError`, `OrgRemovedError`, `OrgMismatchError` or
`PartialWriteError` with what already landed. Both headless edits run
`write_errors.check_role_organization` before any Attio write, refusing a
removed org or one the role does not belong to. The `/find-match` edit gate stays in the Slack handler.

### One record from a flat field map (MCP v1)

`api/flat_records.py` is what the Wusool MCP (`mcp` module) calls, through this
module's `__all__`. `add_one(kind, row)` takes one bulk-upload row and follows
the same rules: checked by `parse_row`, matched on the domain, and written with
`write_buyer_add` / `write_seller_add` under the bulk write lock. A company that
already holds the role returns the existing record (`status="existing"`) and
writes nothing. `edit_one(kind, role_id, fields)` routes the flat keys to
organization and role fields with `route_fields` and calls `write_buyer_edit` /
`write_seller_edit`; `target_vertical` can't be edited, as in Slack. A null or blank value
empties that field in Attio and Postgres; `can_clear` is false for list-backed fields, which
`route_fields(clearing=True)` refuses instead of ignoring.
`find_records(kind, term)` matches an exact domain, or else a similar company
name (a dotted name like `Booking.com` falls back to the name search). Edits
refuse an inactive role. A preview made with an `owner` can be confirmed and
read only by that person. Bad fields raise `InvalidFieldsError` with structured problems, and nothing
is written. `get_record` returns every field of an active role, keyed like
`edit_one`'s fields (money as a USD amount, dates as ISO). `list_buyer_records` /
`list_seller_records` check each `FieldFilter` against the field catalog (`api/filter_catalog.py`,
built by `record_filters` from the add and edit fields plus every other data column), turn them
into `FieldCondition`s carried by `BuyerFilters`/`SellerFilters`, then call the repositories'
`list_filtered` (active roles of live organizations matching every condition, ordered by name,
one extra row fetched to report `truncated`, `offset` to page). `get_records` can return any
catalog column through `fields`. Both edits take `invoked_via` (`slack` by default, `mcp` here).

### Headless seller add (discovery)

`api/seller_write.py::write_seller_add` is the Attio-first seller write the
`/add-seller` submission calls, kept out of the Slack handler so
`providers/discovery/seller_writer_adapter.py` can call it too. It returns the
created `SellerRole` and raises `PartialWriteError` (`api/write_errors.py`) with
what already landed. The adapter also runs the CRM pre-filter lookup and basic
enrichment, returns the lead unwritten as `UnverifiedSeller` when a provider's
website doesn't match the Maps website (discovery skips it and takes the next
lead; see `discovery/README.md`), then writes once. A reviewed lead's `source_place_id` travels through the
organization-selection and add-form `private_metadata` to the same write
(set only when the organization has none and no other organization holds it). `source_place_id` goes to Postgres only: Attio has
no such attribute, and the sync's `COALESCE` keeps it.

A website-check card's `review_card_token` travels the same way. After a
successful save, the add-seller handler passes it to
`discovery.mark_review_card_added`, which marks the card as added. This is
the one call from this module's Slack handlers into `discovery`.

### Headless buyer add

`api/buyer_write.py::write_buyer_add` is the Attio-first buyer write the
`/add-buyer` submission calls, kept out of the Slack handler so MCP v1 and
bulk upload can call it, shaped like `write_seller_add`. It returns the created
`BuyerRole` and raises `BuyerAlreadyExistsError` or `PartialWriteError`. It keeps
the per-(organization, vertical) lock, so two adds for one vertical create one
Attio entry. `invoked_via` is `slack` or `mcp`.

### Bulk upload (MCP v1 and Slack)

`api/bulk_upload.py` adds a list of buyers or sellers in three steps. Nothing is
created until the person confirms the preview, in Claude or in Slack.

- `preview_buyers(rows)` / `preview_sellers(rows)` validate and dedupe, and
  write nothing. They are all or nothing, for Claude and for a Slack file alike:
  any invalid row returns a `RejectedUpload` with the exact problem on every bad
  row, stores nothing and skips every database lookup, so the sender can fix the
  rows and send the list again. A select field's problem names the allowed values.
  Each problem is structured (`row`, `kind`, `field`, plus a plain `message`), so a
  caller words it its own way without parsing the message; Slack does.
  A clean list returns a `PreviewResult` with the new and existing counts and a
  `preview_id`. One call takes 1 to 1,000 rows. `row_numbers` are the spreadsheet
  lines to report for a file, and `invoked_via` is `mcp` or `slack`.
- `commit(preview_id, requested_by=...)` adds the new rows in the background, one
  at a time, through `write_buyer_add` / `write_seller_add` with the preview's
  `invoked_via` (`mcp` by default, `slack` for a file). A second call while it
  runs returns the current progress. `on_done` is called with the final progress.
- `status(preview_id)` returns the state (`ready`, `running`, `done`,
  `interrupted`) with the added count and the skipped and failed rows. Rows already
  in the CRM when the list was checked count as skipped from the start, so the final
  numbers add up: for 140 rows with 18 existing, 119 added and 18 skipped.

A row is flat: `org_name`, `domain`, and any organization or role field the
Slack add forms offer. Buyer rows also need `target_vertical`. `domain` is the
company's website or domain; it becomes the organization's `domains`.
A seller has `relationship_status` on both the role and the organization, so the
plain key is the role's and `org_relationship_status` is the organization's.
Unknown fields and values outside a select's options make a row invalid, so
nothing is dropped silently. Dropdown values match ignoring case, for a file and
for Claude alike, through one shared matcher (`bulk_columns.match_option`).

A row is existing when its domain matches an organization that already holds
the role: a buyer role for the same vertical, or any active seller role. A
company that exists with a different vertical gets the new buyer role on its
existing organization. Existing organizations are never changed (our data
wins), and existing rows are skipped. The company name is not part of the match.
The host must match exactly, so `shop.acme.com` is not `acme.com`.

`commit` re-checks every row just before it writes, under one lock, so a row
added in the meantime, or a rerun, is skipped instead of duplicated. Each added
row leaves the usual `command_runs` and `activities` record with source `mcp`
or `slack`.

#### Slack: `/bulk-buyer` and `/bulk-seller`

Slack can't attach a file to a slash command, so the command opens a form with a
file input (`api/slack/handlers/bulk.py`, `api/slack/views/bulk_upload_form.py`).
The submission is acknowledged with a "checking" view, then the file is downloaded
(needs the `files:read` scope), read, and checked:

- `api/bulk_file.py` reads a UTF-8 CSV or the first sheet of an `.xlsx` into rows
  keyed by field name. A file that is not the template raises `TemplateError`
  (wrong, missing or repeated headers, unreadable, over 5 MB or 1,000 rows) and is
  refused whole with a link to the template. A bad cell becomes a `CellProblem`.
- `api/bulk_columns.py` holds the human column labels and the conversion of one
  cell to the value the Slack forms produce. Both are built from the `FieldSpec`s,
  so a template can't drift from the fields. Lists split on `;`.
- `api/bulk_report.py` turns problems into text by spreadsheet line and column
  label, never repeating cell contents. The form shows 20; when more exist or
  they don't fit, the full list is attached as a CSV (`files:write`).
- A clean file shows a confirm view; Confirm calls `commit` for the person who
  clicked, and `on_done` posts the result to them.

The template files are generated by
`scripts/generate_bulk_templates.py` into `bulk_templates/`, uploaded by
`infrastructure/terraform/stacks/assets` to a public bucket (`templates/` only), and
guarded by a unit test. Set `BULK_TEMPLATE_BASE_URL` to the stack's
`templates_base_url` output.

Previews and progress sit behind the `PreviewStore` Protocol
(`api/bulk_store.py`). The in-memory adapter keeps them for an hour and forgets
them on a restart; the row re-check is what makes a rerun safe. It is correct
for one server per environment. A Postgres adapter can replace it without
changing callers.

## Why Attio-first, not a Postgres-only write

`scripts/postgres-sync/prod/sync-source-to-prod.ps1` runs on its own schedule and
does a full-column UPSERT from Attio into `seller_roles`/`buyer_roles`/
`organizations`. A Slack-originated Postgres write with no further
protection would get silently overwritten by the next sync cycle. Writing
to Attio first means the sync's source of truth already agrees with what
Postgres is about to store — the next sync converges instead of clobbering.

## Command runs and activities

Every add and edit (Slack, and discovery's auto-created sellers) writes a
`command_runs` row before its Attio writes start, and finishes it as
`succeeded`, `failed` or `partial` (with the Attio writes that landed). That is
the only trace of a command that fails or lands halfway, because `activities`
needs a subject. The ledger is best-effort: `api/command_tracking.py` logs a
failed ledger write and the command carries on.

A successful write also records a `seller|buyer.added|edited` activity in the
same transaction as the Postgres write, linked to the `command_runs` row and
attributed to the Slack user (`system/discovery` for discovery).
`command_runs.invoked_via` is `slack`, `discovery`, `mcp` or `engine`; an `mcp` run is
attributed to the signed-in person's Slack user with activity source `mcp`, and an
`engine` run to the signed-in person's Attio user with activity source `engine`. The payload
holds changed field names, never values.

The Attio webhook sync records `crm.record_created|updated|deleted` activities
with Attio's own actor (`workspace-member`, `api-token` or `system`; the shape
is unverified against a real delivery, so a missing actor is `unknown`). Deletes
now record an event too, only when a row matched. Every event is also logged to
`attio_raw_events` (pruned after 90 days) for replay, and the webhook's deal
sync writes `deal_stage_events` when the stage really changed. The nightly full
resync records none of these, and records its own run in `attio_sync_state`.

## Dual write and the core gap report

The webhook and the nightly resync also write the `core` schema, through the mirror
in `crm` (see its README). `persistence/core_projection.py` maps
each public write's params onto core records. It does no I/O: parent references stay
as Attio ids, and money keeps only USD, since core has no currency column.

- **Webhook.** Each delivery's raw body is stored in `audit.raw_inputs`, keyed on its
  SHA-256. Each changed row records an event keyed `attio:<sha256>:<entity>:<core id>`, so a
  redelivery reuses it. A delete marks the core row `removed`.
- **Nightly resync.** Each changed row records an event keyed
  `resync:<run>:<table>:<n>:<entity>:<core id>`. All batches of a run share one tally, which the run logs. Attio deletions found by
  the resync set `removed_at` on the core row. The resync syncs users first: `sync_all_users`
  mirrors each workspace member into `core.users`.

`scripts/core_gap_report.py` compares live public rows with their core rows, entity by
entity, on the Attio key. It counts rows missing on either side, `removed_at` mismatches
and field mismatches, and prints the result as JSON with up to five sample keys per entity.
Link sets are compared too. For organizations, buyer roles and seller roles, each live row's
Attio titles are resolved through `ref` and compared with its core link codes. A row whose
codes differ is a mismatch. Titles `ref` cannot map yet are counted as `unresolved_titles`,
and do not count. A buyer role's target sector is compared the same way.

A live deal is reported as `expected_missing`, and does not count, when its stage `ref`
cannot resolve yet, it has no owner, or its client has no live core role (a pairing's seller
needs a seller role). Its owner is Deal Owner, or else the workspace member who created it
(`raw_attio` `created_by`), matched in `core.users`; an API-token creator gives no owner.
A role is `expected_missing` when it is inactive, its organization is not in core (counted
there), or, for sellers, its organization already holds core's single live seller role. An
organization whose primary domain core gives another organization counts as
`expected_field_mismatch`. Each link gap carries `samples` with both sides' codes.

### The backfill (AZM-184)

`scripts/core_backfill.py` copies the existing public rows into core once, through the same
projection and mirror, so it writes exactly what the webhook writes. It reads `raw_attio`
from each public table; notes are re-fetched read-only from Attio, since `public.notes`
keeps no payload. Areas run in foreign-key order: users, organizations, people, buyer roles,
seller roles, mandates, notes.

- `--mode report` runs every write and rolls it back, so the database's own constraints
  decide what would not fit. It rolls back after each area, so no lock outlives the area
  while the dual write is on; a `parent_missing` there may clear in the write run. On the
  scratch restore, add `--single-transaction` to keep one transaction across all areas. `--mode write` commits every 200 rows and runs
  the gap report at the end.
- Each row stores its payload in `audit.raw_inputs` (source `backfill`, `attio:<id>`) and
  records events keyed `backfill:<run>:<area>:<entity>:<core id>`. Unchanged rows write
  nothing, so a rerun adds no rows and no events. Resume with `--areas` and `--from-batch`.
- A `database_error` stops the run in both modes. A row whose core `attio_synced_at` is newer
  than the run's read is skipped as `newer_in_core`; an empty `raw_attio` as
  `raw_attio_missing`. Inactive duplicate roles and local-only notes are skipped by decision.
- Every skipped row is logged (`core backfill unplaced {...}`) with a proposed action, and
  `--out <dir>` also writes `summary.json` and `unplaced.csv`.

After the CRM areas, `scripts/core_backfill_copies.py` copies every other public table as
plain SQL, re-keyed to core: runs, matching, discovery, enrichment, meetings and summaries,
activities, stage history, Attio guards and raw events. It also writes the mandate details
(team, terms, material cards, legacy counts) and person enrichment. The `search_lists` area
fetches the nursery and pharmatech lists read-only from Attio into the prospect list tables.
Tables that were empty on prod are checked, and any row found is reported.
Email and calendar (`email_calendar`) move onto one delegated Google connection per mailbox in
`INTERACTIONS_MAILBOXES`, written as #568 writes it, or onto the user's existing live row.
Pairing deals are sorted after the other deals, so a buyer's own buy-side deal lands first.

Recovery is fix-forward: correct the script and rerun. Run it only from the deployed
toolkit image, never from a laptop.

The full resync runs the report after its own work, only while `CRM_CORE_DUAL_WRITE` is on
(off, nothing writes core, so every row would read as a gap). It fails when the unexpected
gaps exceed `CORE_GAP_THRESHOLD` (default `0`). The nightly workflow then sends the
"Core mirror gap above threshold" notice instead of the generic failure notice.

## Deletions: Attio is the only place a record can be deleted

Postgres is a mirror of Attio for six tables — `organizations`, `person`,
`deals`, `notes`, `buyer_roles`, `seller_roles`. A record deleted in Attio
must disappear from Postgres too, and the mirror runs **one way only**: there
is no Postgres-originated delete, no `/remove-*` command, and
`AttioClientProtocol` has no `delete` verb at all. Deleting Postgres-first
would be worse than useless — the nightly resync re-reads Attio and
resurrects the row.

The mirror is a **soft delete**. Each of the six tables carries a
Postgres-only `removed_at timestamptz` (no Attio attribute corresponds to
it). `record.deleted` / `list-entry.deleted` stamps it via
`persistence/attio_sync.py`'s `delete_*` functions, dispatched from
`application/attio_sync.py`'s `_RECORD_DELETE_METHODS` /
`_LIST_DELETE_METHODS`; every upsert resets it to `NULL`, so a record
re-created in Attio comes back live rather than staying flagged. Consumers
must therefore filter `removed_at IS NULL`.

Soft rather than hard delete because a `DELETE` here destroys data Attio
cannot rebuild: `deals` cascades into `deal_stage_events` and `documents`,
both role tables cascade into `match_results`, and
`notes.{buyer,seller}_role_id` / `tool_runs.{buyer,seller}_role_id` declare
no `ON DELETE` at all — so deleting a referenced role raises a foreign-key
violation instead. The `ON DELETE CASCADE` clauses are left in place
deliberately: with nothing hard-deleting these rows they are unreachable.

Two keys differ from the sync path's usual `attio_id`: `notes` is keyed on
`id` (which holds the Attio record id verbatim for Attio-originated notes),
and the role deletes are keyed on **`legacy_entry_id`**, because
`list-entry.deleted` reports the list entry and that id is the only
Attio-derived identity those rows have.

## Excluded fields

Not every column on `organizations`/`seller_roles`/`buyer_roles` is
writable from Slack (same eligibility list for both edit and add):

- `organizations.connection_strength` — Attio-system-managed, never writable.
- `seller_roles.readiness_band` — was unwritable while its Attio select had
  zero options; the four (Early, Developing, Sale Ready, Market Ready) were
  added 2026-09-07, so this is now only a Slack-form gap.
- `readiness_score`, `lead_quality_score`, `acquisition_enrichment`,
  `deals_introduced`, `deals_converted` — both manual- and pipeline-written;
  editing from Slack risks the same silent-overwrite problem this design
  exists to avoid. Needs explicit sign-off before inclusion.
- `seller_roles.intake_source` — included, gated behind a "this is a
  correction" checkbox on the edit form.
- `buyer_roles.key_contact`, `organizations.owner` — genuine editable
  fields, excluded only because both are reference types (Person/User) and
  no search-and-select UI exists for those yet — not a policy question.
- Multi-select org fields other than `sector_focus`, and
  `last_interaction_at` — deferred, not built.

## Setup

Secrets (`DATABASE_URL`, `SLACK_BOT_TOKEN`, `SLACK_SIGNING_SECRET`,
`ATTIO_API_KEY`, `ATTIO_WEBHOOK_SECRET`) come from AWS Secrets Manager at
startup (see `server/README.md`). Non-secret settings come from the
environment or `server/.env` (see `.env.example`), including `ATTIO_IS_TEST` — which half of the single shared SOURCE workspace this
instance owns. `true` (the default) stamps every record it creates
`is_test = true`, refuses to edit production records, and ignores inbound
Attio webhooks entirely; `false` is the inverse. In the deployed
environments it is templated from Terraform's `var.environment`.

`CRM_CORE_DUAL_WRITE` (default `false`) turns the core mirror on, and `CORE_GAP_THRESHOLD`
(default `0`) sets how many unexpected gaps the nightly report tolerates. Both are in
`server/.env.example`.

## Running standalone (dev/testing only)

```bash
uv run uvicorn --factory app.modules.ddl_commands.bootstrap:create_app --reload
```

- `GET /health`, `GET /readiness` (alias `/ready`), `POST /slack/events` —
  same shape as `matching_engine`'s. `POST /webhooks/attio` — inbound Attio
  webhook sync, signature-verified.

## Testing

```bash
uv run pytest
```

DB-backed integration tests insert their own throwaway rows inside a
rolled-back transaction — nothing is ever persisted, and the suite never
needs a real `wusool_crm`. Attio-touching code is unit-tested against a
mocked HTTP layer only — **nothing in this suite talks to real Attio**;
smoke-test at least one real `/edit-seller` and one real `/add-seller`
against a low-stakes DEV org before deploying a change to the create path.

## Where to go next

New to this module? See [`HOW-TO-READ.md`](HOW-TO-READ.md).

## History: the schema-authority correction

An earlier version of this bot added a `bot_managed_at`/`bot_managed_by`/
`removed_at` migration on `seller_roles`/`buyer_roles` and built
`/remove-seller`/`/remove-buyer` on top of it, without the data engineer's
sign-off. That was wrong — schema changes aren't this bot's call. Both were
reverted. The sync-collision problem those guard columns existed to solve
is now handled by writing to Attio first instead (see above).

`removed_at` has since come back to those two tables, and to `deals`/`notes`,
in migration `b8c41e7d09a2` — with sign-off, and for a different reason: it
mirrors a deletion **authored in Attio** (see "Deletions" above), not one
authored by this bot. `bot_managed_at`/`bot_managed_by` and the `/remove-*`
commands stay reverted, and nothing about that reversal is being
re-litigated.

## Known limitation: concurrent writes to the same organization

`DdlCommandsService.create_seller`/`create_buyer` re-check for an existing
*active* role immediately before the Postgres insert. That check used to be
backed by `UNIQUE(org_attio_id)` on `seller_roles`/`buyer_roles`; the
2026-08-28 migration (`b8f4c1e93a56`) moved that constraint to
`legacy_entry_id` so an org can hold one row per SOURCE Attio entry, which
left the check unbacked — two submissions could both pass it before either
committed and both write `is_active=true`.

It is now serialized by a row lock on the parent `organizations` row
(`OrganizationRepository.lock`), taken inside the same transaction before
the check: a second `/add-seller` for the same org blocks there and only
reads once the first has committed, so it sees the new role and raises
`SellerAlreadyExistsError`. Two things that deliberately does not do:

- It doesn't stop the losing submission from having already created a
  duplicate *Attio* entry, since the lock is taken after the Attio writes
  (see "Why Attio-first"). `_reconcile_active_entry` demotes that entry on
  the next sync — that's what `is_active` is for. Closing this too would
  mean holding the lock across the Attio round-trip: the per-org advisory
  lock discussed here previously, still not built.
- It's a use-case-level guarantee, not a DB constraint, so it doesn't
  constrain the webhook sync path or a future direct writer. A partial
  unique index (`org_attio_id` WHERE `is_active`, or `(org_attio_id,
  target_vertical)` for `buyer_role`, whose active grain is one role per
  vertical) would, but Postgres can't
  defer a partial unique index and `sync_buyer_role`/`sync_seller_role`
  promote an org's new winner before demoting the old one inside a single
  transaction — so that index would reject every duplicate-entry promotion
  unless those loops are reordered losers-first first. Note also the
  pre-existing duplicate `org_attio_id` rows in production, predating this
  bot: such an index would need a dedupe before it could be built.

## Out of scope (for now)

- `/remove-seller`, `/remove-buyer` — see "History" above.
- Any authorization/allowlist restricting who can run these commands.
- Horizontal scaling — the in-memory idempotency store is single-process
  only, same limitation `matching_engine` has.
