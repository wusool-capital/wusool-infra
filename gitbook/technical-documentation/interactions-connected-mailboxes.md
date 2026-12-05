# Connected mailboxes

Anyone can connect their own Gmail and Calendar on the Engine's Profile page. The interactions engine then reads their mailbox on every pass.

## How it works

- **Switch:** `GOOGLE_CONNECT_ENABLED`, off by default. It also needs `GOOGLE_TOKEN_SECRET_PREFIX`, such as `/wusool/dev/google-tokens`. Terraform's `google_tokens_enabled` lets the Toolkit role write those secrets.
- **Consent:** the person ticks both the Gmail and Calendar boxes on Google's screen. The Engine refuses a different Google account from the one they signed in with, and a grant missing either box.
- **Storage:** the refresh token is a Secrets Manager secret. Only its ARN is stored, in `comms.user_connections`. A person has one live Google connection.
- **Backfill:** the first pass for a new mailbox runs the usual 12-month backfill. No separate job exists.

## Which token reads which mailbox

| Mailbox | Token used |
| --- | --- |
| Listed in `INTERACTIONS_MAILBOXES` (Jules, Ramzy) | The person's own grant, then delegation if they have not connected |
| Anyone else who connected | Their own grant only |

If Google rejects a grant, the connection shows as needing attention until the person connects again. If the connections table can't be read, the listed mailboxes still sync.

## Settings

| Setting | Default | Purpose |
| --- | --- | --- |
| `GOOGLE_CONNECT_ENABLED` | `false` | Lets people connect their own Gmail and Calendar. |
| `GOOGLE_TOKEN_SECRET_PREFIX` | none | Secrets Manager path for refresh tokens. |
| `GOOGLE_TOKEN_AWS_REGION` | `eu-central-1` | Region of those secrets. |

Each environment also needs its Google OAuth client to list `https://<engine host>/api/v1/connections/google/callback` as a redirect address. Stopping and recovery steps are in the Google access runbook, `docs/runbooks/google-delegation.md`.
