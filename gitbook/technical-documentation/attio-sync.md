# Attio and database sync

## What it does

Attio is the CRM of record. PostgreSQL (`wusool_crm`) is the application's
mirror of it, used for matching, Toolkit workflows, meetings, and lead-tool
bookkeeping. Two mechanisms keep the mirror current: a real-time webhook and a
nightly full resync. With the dual write on, the same syncs also fill the `core`
schema.

## Test and production records

There is one Attio workspace. Every system-created record carries an
`is_test` flag, and an **unset flag counts as production**: records created
before the flag existed have none.

- **Production** ingests webhooks and runs the nightly resync, skipping test
  records.
- **Development** ignores every Attio webhook, returning 200 so Attio keeps
  the subscription. The resync refuses to run in test mode. The development
  database is a hand-seeded sandbox, not a mirror.

## The webhook

![How the webhook syncs a change](../.gitbook/assets/attio-webhook.svg)

`POST /webhooks/attio` is the only public sync endpoint.

1. The Attio signature is checked; a bad one returns 401, and a malformed
   payload returns 400.
2. Events from another workspace are dropped with a warning, still returning
   200. Events with no workspace ID pass through.
3. The endpoint returns 200 at once and processes events in the background.
   Each event re-fetches its record from Attio and checks it belongs to this
   environment's side.

| Attio event | Mirrored to |
| --- | --- |
| `record.*` for organizations | `organizations` |
| `record.*` for people | `person` |
| `record.*` for deals | `deals` (Attio's current deal object, not the legacy one) |
| `record.*` for notes | `notes` |
| `list-entry.*` for buyer and seller roles | `buyer_roles`, `seller_roles` |

Each synced event also writes a typed `activities` row
(`crm.record_created`, `crm.record_updated`, or `crm.record_deleted`) that
names the Attio actor when Attio sends one. A deal's stage changes go to
`deal_stage_events`, and each event is logged to `attio_raw_events` for 90
days. Every other event is ignored.

A deal's `deal_stage` (one of 10 stages) syncs to `deals.stage` and its
`deal_status` (Active, On hold, Passed or Lost) to `deals.deal_status`, both
as the option title. The two were split on 14 Nov 2026 (AZM-169).
`deal_stage_events` rows from before then keep the old stage names.

## Deletions

Records are deleted only in Attio. A `*.deleted` event sets the mirrored
row's `removed_at` timestamp instead of deleting it, because matches, notes,
and tool runs reference these rows. A record re-created in Attio comes back
live. Notes use `notes.attio_id` to tell Attio-created notes apart from local
ones whose Attio push failed. Only notes with a known Attio ID take part in
deletion reconciliation.

## The nightly resync

![How the nightly resync runs](../.gitbook/assets/attio-resync.svg)

- **When:** every day at 22:00 UTC (02:00 in Dubai), and on demand from the
  workflow.
- **How:** the `nightly-attio-sync` workflow signs in to AWS through OIDC,
  then uses SSM to run the resync inside the already-deployed Toolkit
  container image. RDS is private, so only the Toolkit instance can reach it.
  The job has a 30-minute timeout, and the resync inside it stops after 15
  minutes.
- **Order:** users, then organizations, then people and deals in parallel,
  then roles, then notes, in pages of 500.
- **Writes back to Attio:** role reconciliation sets the `is_active` flag in
  Attio when an organization has more than one entry for the same role.
- **Guards:** an empty listing from Attio is never treated as "delete
  everything", and the final count check runs after deletion
  reconciliation.
- **Bookkeeping:** it deletes raw events older than 90 days and records
  its counts in `attio_sync_state`. It writes no `activities` rows.

The job signs in with its own narrow role, `wusool-gha-attio-resync-prod`.
Only this workflow can use it. If no Toolkit instance is running, the job
fails, unless production is deliberately set to `create_instance = false`.
A failure alerts the production infrastructure topic. Each successful run
also records a heartbeat in CloudWatch. If none arrives for 30 hours, an
alarm alerts the same topic. That catches nights the workflow never runs.
The window is 30 hours because GitHub often starts the schedule up to three
hours late.

A core gap report then compares public and `core` rows. The run fails above
`CORE_GAP_THRESHOLD` (default `0`), and the workflow sends the core-gap notice.
See [Dual write to the core schema](dual-write.md#the-core-gap-report).

## Writes from the Toolkit

- Profile commands write Attio first, then PostgreSQL, so the next sync agrees
  with what was stored. Each attempt is also recorded in `command_runs`,
  including failed and partial writes.
- Lead tools write Attio first, then placeholder organization and person rows
  and an activity in PostgreSQL. The mirror fills in the full records.
- Scribe meetings create an Attio note, with or without an organization.
- The interactions engine writes its fields to Organizations and Person, changed values only. The webhook mirrors them back like any other edit.

## Failure behavior

- An Attio-first write can partly succeed across several records; the
  Toolkit reports what landed, and the sync converges the rest.
- A PostgreSQL-only edit to a mirrored field is overwritten by the next
  resync. Fix data in Attio.
- If Attio shows a change but PostgreSQL doesn't, note the record ID, field,
  value, and edit time. Then check webhook processing and the last resync
  before touching the database.
- If the resync fails, keep the workflow run URL and logs, and confirm no
  empty or partial page was accepted before retrying.
- The notes backfill script is dry-run by default and must never guess an
  Attio ID from a local UUID.
- History writes (`activities`, `deal_stage_events`, `command_runs`) never block
  the change they describe. A failed one is logged and raises the
  `history-write-failed` alarm. The history is append-only, so a missed row
  can't be backfilled; see the database runbook.

Runbooks in the repository: `docs/runbooks/attio-sync-failure.md`,
`docs/runbooks/database-and-migration-failure.md`, and
`docs/runbooks/deployment-failure-and-rollback.md`.

## Schema changes

PostgreSQL changes go through reviewed Alembic migrations; runtime code never
alters tables. Attio schema changes need the mapping, validation, and CRM
schema documentation updated together.

### Interaction fields

Organizations and Person carry interaction fields that the interactions engine
(AZM-159) writes to Attio. The webhook and the nightly resync mirror them into
PostgreSQL like any other attribute.

| Attio attribute | Type | PostgreSQL column |
|---|---|---|
| First / Next Interaction At | timestamp | `first_interaction_at`, `next_interaction_at` |
| First / Last Email Interaction At | timestamp | `first_email_interaction_at`, `last_email_interaction_at` |
| First / Last / Next Calendar Interaction At | timestamp | `first_calendar_interaction_at`, `last_calendar_interaction_at`, `next_calendar_interaction_at` |
| Last Interaction Channel | select: Email, Meeting | `last_interaction_channel` |
| Last Interaction Subject | text | `last_interaction_subject` |
| Last Interaction Owner | actor reference | `last_interaction_owner` |
| Strongest Connection User | actor reference | `strongest_connection_user` |

The two actor columns reference `users.attio_id`. The sync stores NULL when
the workspace member is not in `users` yet. `last_interaction_at` and
`connection_strength` existed before and are unchanged.

## Code

`server/app/modules/attio` (client and value handling) and
`server/app/modules/ddl_commands` (webhook, mirror, and the resync script).
The workflow is `.github/workflows/nightly-attio-sync.yml`. Migration-era
scripts are under `infrastructure/crm-sync` and `server/scripts/postgres-sync`.
