# Incident: Google access for the interactions engine

## Purpose

Set up, rotate, revoke, and recover the Google service account that lets the
interactions engine read the team's Gmail and Calendar.

## Impact

The interactions engine stops reading new mail and meetings. Nothing else
depends on it: matching and the lead tools don't use it. When Attio writes are on,
Organizations and Person stop receiving new interaction values. Interactions already stored stay in PostgreSQL.

## Symptoms

Look for these lines in the Toolkit CloudWatch log group.

- `interactions_not_started: GOOGLE_SERVICE_ACCOUNT_JSON is not set`, or
  `... is not valid`. The loop never started.
- `interactions_sync_failed mailbox=<address> source=<gmail|calendar>`. The
  traceback usually ends in `Google refused a token for <address>: <reason>`.
- `interactions_pass_skipped: another instance holds the lock` on every round.
  This is normal if a second instance runs the loop. It is a fault if only one
  does.
- `interactions_gmail_bookmark_expired` or
  `interactions_calendar_sync_token_expired`. Expected after a long outage; the
  engine recovers by itself.
- `interactions_calendar_no_sync_token`. Google issued no token, so the engine
  re-reads the last seven days of calendar on each pass.

## Severity

P3: nothing user-facing depends on it today. Raise it if a later stage writes
these fields to Attio.

## Set up

1. In the Google Cloud project that owns the service account, enable the Gmail
   API and the Google Calendar API.
2. Create the service account. It needs no IAM roles.
3. The organization blocks service-account keys by default through the
   `iam.disableServiceAccountKeyCreation` policy. An Organization Policy
   Administrator turns it off for this project only. Then create a JSON key.
4. Store the key as `GOOGLE_SERVICE_ACCOUNT_JSON` in the environment's toolkit
   secret in Secrets Manager. Delete the downloaded file. Never paste the key
   into chat, a ticket, a `.env` file, or the repository.
5. A Workspace super admin opens the Admin console, then Security, Access and
   data control, API controls, Manage Domain Wide Delegation. They add the
   service account's numeric Client ID with exactly these scopes, comma-separated:
   `https://www.googleapis.com/auth/gmail.readonly,https://www.googleapis.com/auth/calendar.readonly`
6. Set `INTERACTIONS_MAILBOXES` to each mailbox's **primary** address, separated
   by spaces. Leave `tech@` out: it is a system inbox.
7. Set `INTERACTIONS_ENABLED=true` in **one** environment only. Development and
   production share one Google tenant. Then restart the Toolkit.
8. Watch the logs for an `interactions_pass written=...` line. The first pass
   backfills 12 months and can take hours for a large mailbox.

## Diagnosis

1. Read the log lines above to see which of the cases applies.
2. For `Google refused a token for <address>`, the reason comes from Google's
   token endpoint. Check that the delegation entry exists for this Client ID with
   both scopes, and that the address is a real primary mailbox. An alias isn't
   documented as accepted.
3. For HTTP 403 from Gmail or Calendar, check that both APIs are enabled in the
   project that owns the key.
4. For repeated HTTP 429, the mailbox has used its quota: 6,000 units a minute per
   user, where fetching one message costs 20. The engine paces itself to 250
   messages a minute, so look for another tool using the same mailbox.
5. For no `interactions_pass` lines at all, check `INTERACTIONS_ENABLED` and that
   the key parses.
6. To see whether a pass is running, check the advisory lock:
   `select pid, granted from pg_locks where locktype = 'advisory';`. A crashed
   process releases its lock by itself.

## Recovery

1. A missing or invalid key: store a valid key in the secret and restart the
   Toolkit.
2. A removed delegation or a missing scope: the admin re-adds it. The engine
   retries on every poll, so no restart is needed.
3. An expired bookmark or token: nothing to do. Gmail re-reads from the last sync
   minus one day, and Calendar re-reads its full window.
4. To rotate the key: create a new key, which needs the key-policy exception
   again. Update the secret, restart the Toolkit, then delete the old key in
   Google Cloud.
5. To stop reading at once: the admin deletes the delegation entry, and access
   ends at the next poll. To stop the loop as well, set `INTERACTIONS_ENABLED`
   to `false` and restart.

## Connected users

A person who connected on the Profile page is read with their own grant, not delegation.

1. A person shows as needing attention when Google rejected their grant. They connect again on
   the Profile page. No restart is needed.
2. To stop reading one person: they disconnect on the Profile page, or you set their row in
   `comms.user_connections` to revoked through a reviewed change.
3. When the admin revokes delegation for good, set `INTERACTIONS_USE_DELEGATION` to `false` and
   restart. Listed mailboxes then read only through their own grant, and the key is not needed.
4. To stop all connected reading: set `GOOGLE_CONNECT_ENABLED` to `false` and restart. Listed
   mailboxes keep working through delegation.

## Validation

- The logs show `interactions_pass written=<n> ... failures=0`.
- `select mailbox, source, last_synced_at, backfill_completed_at from
  mailbox_sync_cursors;` shows a row for each mailbox and source. `last_synced_at`
  is within the poll interval once the backfill is done.
- A test email to an outside contact appears in `interactions` after one poll.

## Rollback

Disabling the loop is the rollback. Stored interactions stay in PostgreSQL. To stop
only the Attio writes, set `INTERACTIONS_ATTIO_WRITE_MODE=off` in the toolkit secret and
restart. Values already sent stay in Attio, and `attio_sent_values` lists what was sent. If mail must not
be kept, a data owner can delete the rows through an approved change. The
participants are deleted with them.

## Stale Attio sync

The `interactions-attio-sync-stale` alarm fires when no write round has logged
`interactions_attio_sync_ok` for 30 minutes. A round logs it unless every attempt failed.
A record Attio no longer has (404) is logged as `interactions_attio_record_gone` and counted
as `gone`, not as a failure.
The alarm assumes write mode `on` and a poll interval of at most 20 minutes.

1. Check the container logs for `interactions_attio_write_round_failed` and
   `interactions_attio_write_failed`. A 429 from Attio is retried; a 4xx on one record is
   logged and skipped.
2. `unseeded` above zero means the seed has not run for that object.
3. `ATTIO_IS_TEST is set` means the instance cannot write. Only production writes.
4. Set `INTERACTIONS_ATTIO_WRITE_MODE=off` and restart if the cause is not clear.

## Turning on Attio writes

1. Confirm the shadow-week report passes on fresh data.
2. Run `python -m app.modules.interactions.scripts.seed_attio_sent_values` in the container.
3. Set `INTERACTIONS_ATTIO_WRITE_MODE=dry_run`, restart, and read the
   `interactions_attio_write` counts for a few rounds.
4. Set `on` and restart. Set `interactions_sync_alarm = true` in the prod tfvars so the
   alarm exists.

## Escalation

Escalate at once for a suspected key leak. Revoke first by deleting the
delegation entry, then rotate the key. The Workspace admins own the grant and the
Google Cloud project owner owns the key. Owners are NOT VERIFIED in this
repository.

## Do Not

- Do not widen the scopes beyond the two read-only ones.
  People who connect their own Google account also grant calendar write (`calendar.events`) for Scribe. That grant is theirs, not this delegation's, so the delegation stays read-only.
- Do not turn the loop on in development and production at once.
- Do not store the key anywhere but Secrets Manager.
- Do not add `tech@` or any non-primary alias to `INTERACTIONS_MAILBOXES`.

## Root Cause Follow-Up

Record the failing mailbox, the Google error reason, and whether the delegation
entry or the key changed. Confirm that the first successful pass after the fix
shows `failures=0`.

## Turning on contact creation

1. Check that "Email sync" is an option on Lead Source Detail for both Organizations and Person in Attio.
2. Set `INTERACTIONS_AUTO_CREATE_MODE=dry_run`, restart, and read the `interactions_auto_create`
   counts for a few rounds.
3. Set the mode to `on` and `INTERACTIONS_AUTO_CREATE_MAX_PER_ROUND=1`, restart, and check the one
   new Person and Organization in Attio: name, domain, tag, and the link between them.
4. Raise the cap (the default is 20) once the canary looks right. Production went from 1 to 10 to 20.
5. For the daily review post, set `INTERACTIONS_REVIEW_SLACK_CHANNEL` to the channel id and restart.

A created record can only be undone in Attio: delete the Person and Organization there.
`created_orgs` counts Organizations the round made; `existing` counts addresses Attio already had.

## Turning on the Deal rollup

1. Confirm `INTERACTIONS_ATTIO_WRITE_MODE=on`; the rollup runs inside the write step.
2. Run the seed in the container: `python -m app.modules.interactions.scripts.seed_attio_sent_values`.
   It must say the `deal` object was read and marked done. Until then the rollup writes nothing,
   and the write round reports it as unseeded, which stops the stale-sync line.
3. Set `INTERACTIONS_DEAL_ROLLUP_MODE=dry_run`, restart, and read `deals=` in the
   `interactions_attio_write` line for a few rounds.
4. Set the mode to `on` and `INTERACTIONS_DEAL_ROLLUP_MAX_PER_ROUND=1`, restart, and check the one
   Deal in Attio: last interaction, next interaction, subject, owner and strength.
5. Raise the cap (the default is 500) once the canary looks right.

Turning the mode back to `off` stops the rollup. The fields already written stay on the Deals.
Production followed these steps on 17 November: seed, dry run, one Deal, then all of them.
