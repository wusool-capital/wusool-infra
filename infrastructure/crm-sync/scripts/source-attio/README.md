# SOURCE Attio Within-Workspace Migration

This folder migrates the SOURCE Attio workspace's own native Companies,
People, Deals, `buyer_brain`, and `valuation_tool_leads` into **new custom
objects/lists built in that same workspace** (`organizations`, `person`,
`deal` ["Deals_V2"], `buyer_role`, `seller_role`). The read side and the write
side are the same workspace, via the same `SOURCE_ATTIO_API_KEY` for both. The
native objects/lists are never written to -- only ever read from.

This is now the only Attio migration tooling in the repo. A `dev-attio/`
sibling used to migrate SOURCE into a separate DEV workspace; that workspace
was retired on 2026-09-07 in favour of one SOURCE workspace serving both
environments, discriminated by the `is_test` checkbox, and the tooling was
deleted with it (see `CHANGELOG.md`).

Because SOURCE and target are the same workspace, there is no
cross-workspace member crosswalk: a Deal's `owner` (a real
actor-reference in SOURCE) is already valid on the target and is passed
through directly; Organization/Person's `relationship_owner` (a plain text
name in SOURCE, not a real reference) is resolved against this workspace's
own live member list instead of a hardcoded name-to-id table.

## Command surface

Run only these public scripts:

| Script | Responsibility |
| --- | --- |
| `sync-all-within-source.ps1` | Single entry point for a full migration run. Wraps `sync-objects.ps1`/`sync-lists.ps1`/`backfill-notes.ps1` in the required dependency order (`organizations -> person -> buyer_role -> seller_role -> deal -> note`), fails fast on the first error, and accepts `-Entities` to run a subset instead of everything. `-Entities deal -DeleteOrphaned` deletes target Deal records whose `legacy_attio_id` no longer exists in SOURCE. Idempotent, safe to re-run. |
| `ensure-schema.ps1` | Validate or create the approved target object/list schema. Does not migrate records. |
| `sync-objects.ps1` | Migrate Organizations, Persons, and Deal. |
| `sync-lists.ps1` | Migrate Buyer Role and Seller Role. |
| `backfill-seller-intake-source.ps1` | One-off backfill, carried over from the retired `dev-attio` tooling -- likely not needed for a fresh migration; verify before running. |
| `backfill-notes.ps1` (its own note timestamp field is `note_created_at`, not `created_at` -- Attio reserves that slug for a protected system attribute on every custom object; writing to it 400s with `system_edit_unauthorized`, confirmed live 2026-08-28) | One-off backfill for the `note` custom object (plural noun "Unified Notes" -- slug is `note`, not `notes`, since Attio reserves `notes` for its own native per-record Notes feature; proposed unified notes table, see `config/target-schema.json`'s `Notes` entry). Populates it from native Companies'/People's own Notes panel (`GET /v2/notes`) plus the migrated `buyer_role` list's `notes` text field -- SOURCE Attio only, no Postgres. Both `note_type=Manual` and `note_type=Meeting` are migrated (nothing is filtered by type); Meeting is auto-detected by content (a `notes.granola.ai` transcript link, confirmed live against real Granola-sourced notes), everything else is Manual. The `note` object itself must already exist (created manually in the UI); this script only manages its attributes and records. Uses `-Workers` (runspace pool) to parallelize the native-notes fetch. Idempotent via a `legacy_note_id` key, safe to re-run. Wired into `sync-all-within-source.ps1` as the last entity in the pipeline. |
| `migrate-deal-stages.ps1` | One-off migration (AZM-169, applied 2026-11-14): Deal_V2 `deal_stage` from 20 values to 10, plus the new `deal_status` select. Phases, each a dry run unless `-Apply`: `plan` (read-only CSV of old → new stage and status per deal, using stage history for On Hold/Passed/Lost/Failed), `schema` (create `deal_status`, rename the six 1:1 stages in place so their history is kept, create Outreach), `records` (pauses the webhook, writes stage and status per deal, resumes it), `archive` (archives the 11 empty old stages). `-Apply` needs `-Confirmation APPLY_DEAL_STAGES_<PHASE>`; `records` also takes `-Limit 1`-`10`. Idempotent: a re-run writes nothing. Run a full resync afterwards so Postgres follows. |
| `stamp-is-test.ps1` | One-off backfill: stamps `is_test = false` on every record that has no `is_test` value, so the Attio UI's "Is Test" filter works. Writes that one attribute and nothing else, pausing the prod webhook for the run. Dry-run by default; `-Apply` requires `-Confirmation STAMP_IS_TEST_FALSE_IN_SOURCE`. Idempotent, and never touches a record that is already stamped either way. Not urgent — see the note below. |
| `split-buyer-roles-by-vertical.ps1` | Re-grains `buyer_role` to one entry per (organization, vertical): the parent org's `sector_focus` titles become `target_vertical`, one entry each. The existing entry is PATCHed into the org's first sector and never deleted, which preserves its entry id and therefore the Postgres row id that `match_results`/`notes`/`tool_runs` point at; sectors 2..N become new entries. Children inherit the parent's `is_active` verbatim, so a superseded duplicate stays superseded in every vertical. Organizations are seeded oldest-parent-first, because reconciliation breaks ties on `created_at` and everything written here shares today's date. An org with no `sector_focus` is left alone with a NULL vertical. Writes a full pre-run backup of the raw list to `outputs/attio_migration/`. Idempotent via `legacy_entry_id = "<parent's>:<vertical>"`. Wired into `sync-all-within-source.ps1` as `buyer_vertical_split`. |
| `backfill-seller-sector.ps1` | Fills `seller_role.sector` (multi-valued, so no fan-out) from the parent org's `sector_focus`, for orgs whose `type` includes `Target` only — on a Target record that column names what the company *is*, which is what a seller's sector means; on an investor record it names what they are hunting. Idempotent, skips an entry that already matches. Wired in as `seller_sector`. `matching_engine`'s seller mapper still reads `organizations.sector_focus`; repoint it only after this has run and been verified. |
| `validate-attio.ps1` | Compare SOURCE counts with canonical target counts after migration. `buyer_role` is checked at its own grain since the re-grain: distinct parents rather than row count, and uniqueness on the live (parent, vertical) pair rather than on the parent. Read-only. |
| `validate-notes.ps1` | Independently re-derives the expected Manual+Meeting note set straight from SOURCE (same classification AND same organizations/person eligibility filter as `backfill-notes.ps1` -- a note whose parent Company/Person isn't migrated yet is excluded from "expected", not reported as missing) and diffs it against what's actually in the `note` object, by `legacy_note_id`, `note_type`, and `content`. Reports specific missing/extra/mismatched records, not just aggregate counts. Read-only. |
| `export-attio-backup.ps1` | Captures the six mirrored Attio entities as raw JSON, so a migration can be rolled back. Read-only; run it before every migration step. |
| `restore-attio-backup.ps1` | Rolls a migration back from an `export-attio-backup.ps1` capture. |
| `detach-notes-from-buyer-roles.ps1` | Moves meeting notes off individual `buyer_role` entries and up to the organization. |
| `normalize-buyer-geography.ps1` | Splits `buyer_role.target_geography` into `target_region` and `target_country`. |
| `repair-buyer-role-is-active.ps1` | Repairs `buyer_role.is_active` per (organization, vertical), using the same rule as the deployed reconciler. Dry run by default. |
| `resume-webhook.ps1` | Restores the Attio webhook subscriptions after a sync run was killed before it could resume them. Dry run by default. |

### Full migration order (`sync-all-within-source.ps1`)

Order is `organizations -> person -> buyer_role -> seller_role -> deal -> note
-> buyer_vertical_split -> seller_sector`. The last two re-grain the role lists
against `organizations.sector_focus`, so they run after everything that writes
either side. Both are re-runnable, which is how a buyer or seller that arrives
after the first run gets its vertical: it lands unclassified and the next run
grains it.

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\infrastructure\crm-sync\scripts\source-attio\sync-all-within-source.ps1                            # dry run, all entities
.\infrastructure\crm-sync\scripts\source-attio\sync-all-within-source.ps1 -Parallel -Workers 8 -Apply # full apply
.\infrastructure\crm-sync\scripts\source-attio\sync-all-within-source.ps1 -Entities deal              # dry run a subset only
```

`-Parallel` only actually speeds up `organizations`, `person`, and
`buyer_role` today (the only entities with a parallel-apply path
implemented) -- `seller_role` and `deal` always run single-threaded
regardless of the flag.

`_internal/schema.ps1`, `_internal/objects.ps1`, and `_internal/lists.ps1`
contain consolidated implementation logic and are not run directly. The JSON
files in `config/` define workspace decisions, field mappings, and target
schema, retargeted for the same-workspace scenario.

## `is_test` and `stamp-is-test.ps1`

One SOURCE workspace serves both environments, split by the `is_test`
checkbox: `true` is dev/test, `false` is production. Every record migrated
before 2026-09-07 has the attribute but **no value**.

That is not a broken state for the pipeline. The REST API's
`is_test eq false` filter matches unset records, and the sync scripts and the
webhook skip only an explicit `true`, so nothing depends on stamping having
happened. What it blocks is *humans*: Attio's UI filter chips offer only "is
true" and "is false" — never "is empty" — so an unstamped record appears in
neither environment's saved views. It also blocks `-StrictIsTest` on
`server/scripts/postgres-sync/prod/sync-source-to-prod.ps1`.

```powershell
# survey only -- writes nothing, prints a per-entity table
.\stamp-is-test.ps1

# a bounded first pass, to see the writes land before doing everything
.\stamp-is-test.ps1 -Entities organizations -Limit 20 -Apply -Confirmation STAMP_IS_TEST_FALSE_IN_SOURCE

# everything
.\stamp-is-test.ps1 -Apply -Confirmation STAMP_IS_TEST_FALSE_IN_SOURCE
```

Do **not** use `sync-all-within-source.ps1 -Apply` for this. It would also
set `is_test`, but it re-runs the whole migration: `_internal/objects.ps1`
layers every mapped field (`lead_source`, `is_active`, ...) back over each
record from SOURCE's native objects. That clobbers every manual Attio edit
made since 2026-08-26 and refires the SOURCE-to-prod webhook for thousands of
records.

Re-run the dry run afterwards; every "to stamp" column should read 0.

## Prerequisites

The new `organizations`, `person`, and `deal` (title "Deals_V2") custom
objects must already exist in the workspace -- created manually first, this
script only manages their attributes, not their creation. The pipeline
Status field on `deal` (its stage board) also must exist manually first;
its slug is discovered live by attribute type, not assumed to be `stage`.

Set this environment variable without printing or committing its value:

```powershell
$env:SOURCE_ATTIO_API_KEY = "<source-key-with-write-access>"
```

Every apply verifies the connected workspace ID matches
`config/migration-decisions.json`'s `workspace_id`
(`176eb4b0-40a9-419b-b363-784b596a6bbc` -- the SOURCE workspace's own id,
used here as a same-workspace self-consistency check; the key was called
`dev_workspace_id` until the DEV workspace was retired). Never place
credentials in Git, screenshots, logs, or documentation.

## Migration order

```text
Schema preflight
  -> Organizations
  -> Persons
  -> Deal
  -> Buyer Role
  -> Seller Role
  -> Validation
```

### 1. Schema dry-run

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File .\infrastructure\crm-sync\scripts\source-attio\ensure-schema.ps1
```

Review missing attributes, wrong types/cardinality, list parents, relationship
targets, and option drift. Apply approved schema changes only when needed:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File .\infrastructure\crm-sync\scripts\source-attio\ensure-schema.ps1 `
  -Apply
```

### 2. Object dry-run

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File .\infrastructure\crm-sync\scripts\source-attio\sync-objects.ps1 `
  -Limit 0 `
  -Parallel `
  -Workers 4 `
  -ExistingDealsOnly
```

The dry-run reads SOURCE (native) and the target (new custom objects),
matches by `legacy_attio_id`, resolves relationships, builds payloads in
memory, and reports proposed creates, updates, conflicts, and errors. It
performs no writes.

### 3. Object apply

Run only after the object dry-run has no blocking errors:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File .\infrastructure\crm-sync\scripts\source-attio\sync-objects.ps1 `
  -Limit 0 `
  -Parallel `
  -Workers 4 `
  -ExistingDealsOnly `
  -Apply `
  -Confirmation APPLY_SELECTED_OBJECTS_TO_DEV
```

Objects use `PUT` for an existing target record and `POST` for a missing
record. The SOURCE record ID is stored in the target's `legacy_attio_id`;
the target's own record ID is its own identity.

### 4. List dry-run

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File .\infrastructure\crm-sync\scripts\source-attio\sync-lists.ps1 `
  -Limit 0 `
  -Workers 3
```

### 5. Apply lists one at a time

Buyer Role is not applied with `sync-lists.ps1`. That script throws unless
`-IUnderstandThisReflattensBuyerVerticals` is passed, because its `is_active`
rule ignores verticals. To repair the `is_active` flag, dry-run
`repair-buyer-role-is-active.ps1` first, then apply a bounded batch:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File .\infrastructure\crm-sync\scripts\source-attio\repair-buyer-role-is-active.ps1 `
  -Limit 1 -Apply -Confirmation APPLY_IS_ACTIVE_REPAIR_TO_SOURCE
```

Seller Role:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File .\infrastructure\crm-sync\scripts\source-attio\sync-lists.ps1 `
  -Lists seller_role -Limit 0 -Apply `
  -Confirmation APPLY_ALL_SELLER_ROLE_TO_DEV
```

Existing list entries use `PATCH`; missing entries use `POST`. Each list entry
is attached to its resolved target Organization parent.

### 6. Final validation

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File .\infrastructure\crm-sync\scripts\source-attio\validate-attio.ps1
```

The validator is read-only. It compares SOURCE and target object counts. For
lists it reports the raw SOURCE count and the canonical unique-parent count,
because duplicate SOURCE entries for the same parent intentionally become one
target list entry. It also fails on missing SOURCE parents, duplicate target
list parents, a count mismatch, or connection to the wrong workspace.

## Mapping rules to highlight

- SOURCE Companies -> custom `organizations`.
- SOURCE People -> custom `person`.
- SOURCE `associated_company` -> Deal `seller_id`.
- `buyer_id` remains blank on every migrated Deal -- SOURCE `deals` has no
  buyer-referencing field at all, so every migrated Deal is `deal_type =
  Sell-side` by construction.
- Deal value: SOURCE's native `value` is copied straight into the custom
  `deal` object's own `deal_value` field, no currency conversion. Previously
  converted AED->USD via a fixed peg (assuming SOURCE's native `value` was
  always a real AED figure, since DEV's own copy of that field is an
  Attio-locked System attribute permanently stuck at AED) -- dropped
  2026-08-28 after confirming SOURCE's copy has since been manually switched
  to USD for at least some records (DEV's stayed AED-locked and unaffected),
  making per-record currency indistinguishable. See `MoneyValue` in
  `_internal/objects.ps1` for the full history.
- Organization/Person Relationship Status is an optional single select.
  When SOURCE has more than one simultaneously-active value, the one with
  the latest `active_from` wins (`Get-NormalizedRelationshipStatus`); throws
  rather than guessing if timestamps are missing or tied. `client_type`
  (2026-08-28) uses the same latest-wins resolution (`Get-LatestClientType`),
  without Relationship Status's fixed Warm/Cold/Closed vocabulary remap --
  the winning SOURCE title is used as-is.
- Deal readiness fields are optional Booleans.
- `backfill-notes.ps1` upserts, not create-only (2026-08-28): a note whose
  `legacy_note_id` already exists gets its content (and everything else)
  updated in place via `PUT` if SOURCE's content has since changed -- e.g. a
  Granola meeting thread gaining more detail after the fact -- rather than
  staying stale forever. Found via `validate-notes.ps1` catching content
  mismatches on notes the backfill had already "successfully" created.
- List duplicates are canonicalized by parent before writing.
- Ambiguous relationships remain blank and are reported; names are not IDs.

## Outputs and recovery

Plans, summaries, worker logs, and conflict reports are written beneath
`outputs/attio_migration/` at the repository root (gitignored). They are migration evidence, not a staging
database. SOURCE/target records are otherwise transformed in process memory.

All commands default to dry-run. Do not interrupt an apply unless necessary;
if interrupted, rerun from the beginning because writes are idempotent.
