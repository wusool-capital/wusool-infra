# Dual write to the core schema

## What it does

The Engine's `core` schema is filled beside the existing public tables. With the
dual write on, each write that changes a public row also writes its `core` row,
in the same database transaction. The public write still commits if the core row
cannot be written. That row is skipped and counted instead.

Attio stays the CRM of record. The Toolkit's matching, lists and lead tools still
read the public tables. A few buyer and seller fields come from `core` (see below).

## Turning it on

The dual write is off by default. Set `CRM_CORE_DUAL_WRITE` to `true` for the
Toolkit and restart it. Turning it off stops new core writes. Rows already
written stay in `core`.

The nightly report's failure threshold is `CORE_GAP_THRESHOLD`, which defaults
to `0`.

## What is mirrored

| Source | Written to `core` |
| --- | --- |
| Attio webhook: organizations, people, deals, notes, buyer and seller roles | Organizations, people, mandates, notes, buyer and seller roles, and their interaction stats |
| Nightly resync | The same records in batches, plus workspace members as users |
| Deal approval in matching | A mandate, through the Attio webhook that follows it |
| Website lead tools | Name-only organization and person rows, so their links resolve |
| WusoolScribe meetings and notes | Meetings (only with a desktop install ID), and notes |

Interaction rows are not mirrored, but their rollups are: the last and next interaction
on each organization, person and deal. Changes from the Engine,
Slack, MCP and the interactions engine reach `core` through the Attio webhook.
Those writes go to Attio first.

## Skipped rows

A row is skipped, not failed, when the core schema cannot hold it yet:

- `ref_missing:<table>`: a reference table, such as a deal stage, is not seeded.
- `parent_missing:<parent>`: the row's organization or person is not in `core` yet.
- `owner_missing`: a deal has no owner, so its mandate cannot be written.
- `ref_missing:attio_option_map`: an Attio option title has no reference code yet. Only that
  link is skipped, and its row is still written.
- `invalid_value` and `constraint_violation`: a value breaks a core rule.
- `database_error`: the database refused the core write for another reason, such as
  a missing grant. The log names the error class and its SQL state.

The nightly resync logs a tally of each entity's written, unchanged and skipped
rows, with the skip reason. The public write is never rolled back for a skip:
each core call runs in its own savepoint.

The app connects as `wusool_app`, which may delete only from tables a migration
grants. A new core delete needs that grant in its migration. CI runs the core tests
as `wusool_app` and checks the grant for every table the app deletes from.

## Links to reference data

Organization types, sector, stage and geographic focus, and categories are linked to the
reference data. So are a buyer role's target regions, countries and sector, a seller
role's sectors, and a person's roles. Each link holds a reference code, not an Attio title.
A person's roles come from the `role` multi-select only, not the job title.

A title becomes a code through the Attio option map in the reference data. Geographies also
match country and region names. The reference data is seeded by migration `a7d31e9c5f04`, so
the links fill on the next sync. A title the seed does not map stays empty and is counted as
skipped. Mandates land the same way: their stage titles resolve through the seeded stage map.

A changed set replaces the old links, and the organization or role records the change as one
event. An unchanged set writes nothing.

## Attio fields in core

Some Attio fields have no public column, so they reach `core` from the raw Attio record.

| Attio field | Core column |
| --- | --- |
| `legacy_attio_id` on organizations, person and deal | `legacy_attio_id` on `core.organizations`, `core.people` and `core.mandates` |
| `legacy_note_id` on note | `legacy_note_id` on `core.notes` |
| `legacy_entry_id` on buyer role and seller role | `legacy_entry_id` on `core.buyer_roles` and `core.seller_roles` |
| `avatar_url` on organizations | `avatar_url` on `core.organizations` |
| `role` on person | `core.person_roles`, through the reference data |

A role's `legacy_entry_id` is Attio's own attribute, the entry's id in the old workspace. The
public column holds the current entry id instead, which core keeps as `attio_entry_id`. A legacy
id that another record holds is skipped as a constraint violation. Mandates allow duplicates.

## Interaction stats

Each organization, person and deal carries the interactions engine's rollup. An organization
or person records its first, last and next interaction. It also records its email and calendar
touches, its last channel and subject, and its last owner. It records its strongest connection too.

A deal records its last and next interaction. It also records its last subject and owner, and its
connection strength. Each record has one stats row, written with the record.

The channel keeps only `email` or `meeting`. Owners and connections resolve to core users. An
owner Attio does not know stays empty, and the record still writes. A stats row writes only when a
value changes. Each changed value is recorded against the record, so the history shows what moved.

## Events

Each core change is recorded in `audit.events` as `<entity>.synced` or
`<entity>.removed`, with its source. A webhook delivery keeps its raw body in
`audit.raw_inputs`, keyed on its SHA-256. Each changed row gets its own event, so
every record's history shows when it was created and changed. The event key joins
the delivery or resync batch with the row, so a redelivery or rerun adds nothing.

## The core gap report

After each full resync, a report compares every live public row with its `core`
row. For each entity it counts:

- rows missing from `core`, or in `core` but not in the public tables,
- rows whose `removed_at` differs,
- rows whose shared fields differ.

It also compares the links, including person roles. A title the reference data cannot map yet is
expected, and does not count against the threshold. A person's public role falls back to the job
title, so a person with no role can show as a gap.

Every mandate needs an owner. When a deal's **Deal Owner** is empty in Attio, the
person who created the deal in Attio becomes its owner. A deal created by the
Toolkit's API token has no such person, so it keeps no owner.

Two kinds of live deal are reported as expected gaps, and they do not count. One
is a deal whose stage the reference data cannot resolve yet. The other is a deal
with no owner from either source. Give such a deal an owner in Attio and it reaches `core` on
its next sync.

The resync skips the report while `CRM_CORE_DUAL_WRITE` is off.

The report prints as JSON in the run log. When unexpected gaps are above
`CORE_GAP_THRESHOLD`, the resync fails. The nightly workflow then sends the
**Core mirror gap above threshold (prod)** notice to the production
infrastructure alerts topic. Its first step is in the runbook
`docs/runbooks/attio-sync-failure.md`.

## Rollout order

1. Seed the reference data.
2. Promote to prod with the dual write off.
3. Turn it on in prod with a high `CORE_GAP_THRESHOLD`.
4. Run the backfill.
5. Set `CORE_GAP_THRESHOLD` back to `0`.

Dev has no Attio webhook or nightly resync, so the flag mirrors only dev writes.

## Code

`server/app/modules/crm/persistence/core_mirror.py` (the mirror),
`server/app/modules/crm/persistence/core_links.py` (the link tables),
`server/app/modules/ddl_commands/persistence/core_projection.py` (the mapping from
Attio records), and `server/app/modules/ddl_commands/scripts/core_gap_report.py`
(the report). The event log is in `server/app/modules/events/`.
