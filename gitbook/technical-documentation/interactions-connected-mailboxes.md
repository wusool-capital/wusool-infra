# Connected mailboxes

Anyone can connect their own Gmail and Calendar on the Engine's Profile page. The interactions engine then reads their mailbox on every pass.

The live Profile page shows the person's own name, title, email, WhatsApp number and roles, and saves edits to name, title and WhatsApp. Google is the only connector listed, and only once connecting is switched on. The other connectors on the demo page are not live.

## How it works

- **Switch:** `GOOGLE_CONNECT_ENABLED`, off by default. It also needs `GOOGLE_TOKEN_SECRET_PREFIX`, `/wusool/dev/google-tokens` on dev, `/wusool/prod/google-tokens` on prod. Terraform's `google_tokens_enabled` lets the Toolkit role write those secrets; it is on for both environments, and prod stays off until the switch is set there.
- **Consent:** the person ticks both the Gmail and Calendar boxes on Google's screen. The Engine refuses a different Google account from the one they signed in with, and a grant missing either box.
- **Storage:** the refresh token is a Secrets Manager secret. Only its ARN is stored, in `comms.user_connections`. A person has one live Google connection.
- **Backfill:** the first pass for a new mailbox runs the usual 12-month backfill. No separate job exists.

## Dual write to `comms`

With `CRM_CORE_DUAL_WRITE` on, each saved page is also filed in the `comms` tables, in the same transaction. A row the new schema refuses is logged and skipped. It never rolls back the old write.

- **Mail:** email threads, messages and participants. Mail without a thread, direction or sender stays in the old tables only.
- **Meetings:** calendar events and attendees. An event ends where it starts, because Google's end time isn't carried yet. A cancelled meeting is flagged.
- **Sync position:** one `comms.sync_cursors` row per mailbox and stream.
- **Not written:** touchpoints, which need deal linking, and the 12-month purge. `comms` keeps everything.

Every row hangs off a `comms.user_connections` row. A mailbox read by delegation, like Jules and Ramzy, gets a delegated row once its address is in `core.users`. Its `secret_arn` is `delegated`, and it carries no token. When the person connects, the same row takes their token and keeps its id, so earlier rows stay attached. Until then a mailbox with no row is written to the old tables only.

## Which token reads which mailbox

| Mailbox | Token used |
| --- | --- |
| Listed in `INTERACTIONS_MAILBOXES` (Jules, Ramzy) | The person's own grant, then delegation if they have not connected |
| Anyone else who connected | Their own grant only |

## Disconnecting and connecting again

- **Jules and Ramzy, while delegation is on:** disconnecting revokes their own grant. Their row goes back to delegated, so reading never pauses.
- **After delegation is revoked:** set `INTERACTIONS_USE_DELEGATION` to `false`. They then behave like everyone else, and the service-account key is no longer needed.
- **Anyone else, or with delegation off:** disconnecting pauses the mailbox, logged as paused, not failed. Connecting again reuses the same connection row. The next pass resumes from the saved sync position, so mail and meetings from the gap are filled in. If Google no longer holds that position, the engine re-reads from the last sync.

If Google rejects a grant, the connection shows as needing attention until the person connects again. If the connections table can't be read, the listed mailboxes still sync.

## Settings

| Setting | Default | Purpose |
| --- | --- | --- |
| `GOOGLE_CONNECT_ENABLED` | `false` | Lets people connect their own Gmail and Calendar. |
| `GOOGLE_TOKEN_SECRET_PREFIX` | none | Secrets Manager path for refresh tokens. |
| `GOOGLE_TOKEN_AWS_REGION` | `eu-central-1` | Region of those secrets. |
| `INTERACTIONS_USE_DELEGATION` | `true` | Set `false` once domain-wide delegation is revoked. |

Each environment also needs its Google OAuth client to list `https://<engine host>/api/v1/connections/google/callback` as a redirect address. Stopping and recovery steps are in the Google access runbook, `docs/runbooks/google-delegation.md`.
