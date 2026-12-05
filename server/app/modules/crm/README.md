# crm

Buyer and seller roles for the Engine frontend: reads with server-side filters, search
and cursor paging, and writes sent through `ddl_commands` (Attio first, then Postgres).
The `engine` module composes these reads into page payloads. It also serves the
organization and person look-ups, and mirrors its own role data into the `core`
schema (see "Dual write to core").

It reads the existing tables (`buyer_roles`, `seller_roles`, `organizations`, `person`,
`users`) and, for a few role fields, the `core` tables. When the Phase 0 tables land, only
`persistence/` changes.

## Endpoints (`/api/v1`)

| Method and path | Engine function |
| --- | --- |
| `GET`, `POST /buyer-roles` | `listBuyerRoles`, `addBuyer` |
| `GET`, `PATCH /buyer-roles/{id}` | `getBuyerRole`, `updateBuyer` |
| `GET`, `POST /seller-roles` | `listSellerRoles`, `addSeller` |
| `GET`, `PATCH /seller-roles/{id}` | `getSellerRole`, `updateSeller` |
| `GET /organizations` | `listOrganizations` |
| `GET /people` | `listPeople` |

- **Sign-in.** Every route depends on `identity`'s `CurrentUser`, which checks the
  Cloudflare Access token, and on its `require` permission check. `GET /me` and
  `PATCH /me` live in `identity` (see its README).
- **Lists.** Filters are the Engine's own URL params (`sector`, `geography`, `checkSize`,
  `minEbitda`, `revenue`, `ebitda`, `openToSelling`, `q`), plus `cursor` and `limit` (at
  most 100). Rows are ordered by company name then id. `matched` counts rows under the
  filters and search, `total` counts every live row. These, the filter options and the team list come with the
  first page only; later pages hold rows and their contacts.
- **Edits.** `PATCH` needs `If-Match` with the row's `etag` (428 without, 412 when stale).
  The `etag` is the role's `updated_at`. Only the fields sent change. A value
  can be emptied by sending null, which empties it in Attio and Postgres. Checklists backed by a
  required column (`sector_focus`, geography) and a seller's `openToSelling` can change but not
  be emptied, and are refused with 422. The check and the write are not atomic, so two saves at the same
  moment can both pass. An Attio webhook that echoes a save back also moves
  `updated_at`, so a later edit can get a 412 until the row is reloaded.
- **Add.** `POST /buyer-roles` and `POST /seller-roles` are 201 with `Location` and `ETag`. They use
  the same Attio-first path as Slack's `/add-buyer` and `/add-seller`. A company that already
  holds the role (a buyer role for the sector, or any seller role) is refused with 409
  `buyer_exists` or `seller_exists`. The HQ is one of Attio's countries. An optional
  `Idempotency-Key` header makes a retry safe; see `identity` for how repeats are answered.
- **Look-ups.** `GET /organizations?q=` and `GET /people?q=` return cursor pages of live
  rows, ordered by name then id. `q` matches every word of the name, ignoring case. `limit`
  is 25 by default and at most 100. Organizations come back with `hq` and the first domain as
  `website`. People come back with their organization's name, title and first email. Both
  read `public` and need no core row.
- **Errors.** RFC 9457 problem details with a stable `code`. A write that saved in Attio
  but failed in Postgres is 502 `partial_write`, with `landed` naming what saved; retrying
  the same edit finishes it.
- **Attribution.** Writes run as `invoked_via = "engine"`, attributed to the signed-in
  person's Attio user.

## More fields

Besides the fixed controls, every field the Slack add and edit forms take is available as a
generic `details` list (`key` and `value`): a select's option, a checklist, an amount, a date,
yes or no, a number, a percent, or text. The first page of each list carries the catalog
(`options.fields`: key, label, kind, options and whether the field is on the role or the
company), built from `ddl_commands.columns_for`. The Engine draws each field by its kind. A single
`GET /buyer-roles/{id}` or `/seller-roles/{id}` returns the current values (`details`), read with
`ddl_commands.get_record`; lists do not. The write goes through `edit_one` / `add_one`, which
checks each value against the field's options and type. Keys outside the catalog are refused.

## Fields with no source yet

These are null (the Engine shows "—") and cannot be edited:

- Buyer sectors beyond the single `target_vertical`, and owner.
- Seller owner, sector edits and geography edits.

Two fields come from `core`, and both are read only:

- Buyer `type` is the company's organization types, joined as labels from
  `core.organization_types`. Buyer `doNotContact` is `core.buyer_roles.do_not_contact`, which
  no Attio attribute holds, so only the core tables do.
- Seller `notes` is the latest `core.notes` row linked to the role. Sellers have no notes column.

A role with no core row keeps the defaults: no type, `doNotContact` false, no notes.

A buyer with no check size or no EBITDA floor recorded never matches a filter on it. A buyer
with only one check-size bound counts as open-ended on the other side.

A buyer's or seller's HQ country is editable (`hq`). A seller's open to selling is saved as the exact
Attio `appetite_signal` (`appetiteSignal`); `openToSelling` only groups those for lists and filters.

A buyer's geography is editable. The Engine shows one list, and the Toolkit sorts the picks
into Attio's `target_region` and `target_country`. A group that already has values must keep
at least one, because a multi-select backed by a required column cannot be emptied.

Buyer `status` is the Attio `mandate_status`. Seller `openToSelling` maps the Attio
`appetite_signal`: "No Signal" is Unknown, the two inbound signals are Interested, and
"Warm Introduction / Direct Outreach" is Warm intro.

A seller's sector is the role's own `sector`, or the company's `sector_focus` when the role has
none, which is most roles. The sector column, filter, options and search all use that same value.

The two sectors stay apart in the drawer and the edit form. Each row also carries `companySector`
(the company's `sector_focus`) and, for a seller, `ownSector` (the database's `seller_roles.sector`,
which Attio has no attribute for, so the Engine does not show it).
A buyer's role-level sector is its target vertical (`sectors`). The role-level one is shown under
Buyer or Seller details, read only.

## Dual write to core

`persistence/core_mirror.py` writes the `core` schema beside the public tables. Its
`SqlAlchemyCoreMirror` implements `CoreMirrorPort` and writes each row keyed on its Attio id,
in the caller's transaction, after the public write:

- Each mirror call runs in its own savepoint. A row the core rules refuse, one that needs
  `ref` data that is not seeded, or any other database error is skipped and counted, and the
  public write still commits. Skip codes are `ref_missing:<table>`, `parent_missing:<parent>`,
  `owner_missing`, `invalid_value`, `constraint_violation` and `database_error`.
- `set_organization_score` and `set_person_score` write the interactions engine's
  connection strength score to the core stats row; it has no Attio field, so no webhook carries it.
- Email and domain changes are recorded on the parent person or organization in
  `audit.record_changes` (field `emails` or `domains`, primary first), as link changes are.
- The app role `wusool_app` may delete only where a migration grants it. A new core delete
  needs that grant; `tests/integration/test_core_mirror_app_role.py` fails without it.
- A deal whose stage title is a status (On Hold, Passed, Lost, Failed) takes that status and
  keeps its last real stage: its current core stage, else the latest in `deal_stage_events`,
  else `lead`.
- A deal naming both a buyer and a seller is a `/find-match` pairing (`CorePairDeal`), never a
  mandate. `upsert_pair_deal` writes the seller as a counterparty on the buyer's buy-side
  mandate, keyed by `attio_pair_deal_record_id`, and keeps `counterparty_status_history` in
  step. The stage maps to a status (`counterparty_status`); Passed or Lost is `passed`.
  A buyer with no buy-side mandate gets one from its first pairing (`code_name`
  `buy-side:<buyer attio id>`, no Attio id), which later syncs never change.
- A mandate's owner is its Deal Owner, or else the workspace member who created the deal
  in Attio (`CoreMandate.creator_attio_id`), decided on 4 Dec. With neither, it is skipped
  as `owner_missing`.
- An update is guarded by a diff, so an unchanged row writes nothing.
- Link sets are written from Attio option titles: organization types, sector, stage and
  geographic focus and categories, buyer geographies and target sector, seller sectors, and
  person roles (`core.person_roles`, from the `role` multi-select only, not `job_title`).
  A title resolves through `ref.attio_option_map`, and geographies also through the country
  and region titles. A changed set replaces the old links and records a `record_changes`
  row on the parent. A title `ref` cannot map is skipped and counted as
  `ref_missing:attio_option_map`, and the parent still writes.
- Attio's own fields that the public tables do not carry are mapped from the raw record:
  `legacy_attio_id` to organizations, people and mandates, `legacy_note_id` to notes, and the
  entry's `legacy_entry_id` attribute to buyer and seller roles. That attribute is not the
  current entry id, which stays in `attio_entry_id`. `avatar_url` goes to organizations. A
  legacy id that another core row already holds is written as NULL and logged, and the rest
  of the row still writes.
- Interaction rollups are written beside their parent, in the same savepoint, to
  `core.organization_interaction_stats`, `core.person_interaction_stats` and
  `core.mandate_interaction_stats` (`persistence/core_stats.py`). Attio's `Email` and `Meeting`
  channel titles become `email` and `meeting`, and any other title is left empty. The owner and
  strongest connection resolve to `core.users` and stay NULL when unknown. A changed column writes
  one `audit.record_changes` row keyed on the parent id, as the capture trigger would. A new row
  needs none, because its event covers it.
- Each changed row records an event, `<entity>.synced` or `<entity>.removed`, through `events`,
  before its update.
- Kill switch: `CRM_CORE_DUAL_WRITE`, default `false`. While it is off, `core_mirror()`
  returns a no-op and nothing reaches `core`.

Callers live in other modules: the Attio webhook projector and the nightly resync in
`ddl_commands`, deal approval in `matching_engine`, organization and person stubs
in `lead_magnets`, and meetings and notes in `meetings`. The Engine's own role writes reach
`core` through the Attio webhook, because they write Attio first. Interaction rows are not
mirrored. Only their rollup stats are.

## Layout

`domain/` (frozen dataclasses, errors, look-up hits, core record shapes), `application/`
(the services and the reader, writer, look-up and core mirror ports), `persistence/` (the
Postgres readers and writers, the core mirror and its row mappers), `api/` (schemas,
problems, router).

The role writer, which sends writes through `ddl_commands`, lives in
`ddl_commands/providers/crm/role_writer_adapter.py` and implements `RoleWriterPort`.
`main.py` wires it with `configure_role_writer()`, because `ddl_commands` depends on `crm`
and the reverse import would be a cycle.

## Dependencies

`identity` and `events` (root exports only), `utilities`. `ddl_commands` depends on `crm`, not the other way round.
