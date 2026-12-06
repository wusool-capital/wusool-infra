# connections

Lets a signed-in person connect their own Gmail and Calendar to the Engine.

- `GET /api/v1/connections/google` shows the state; `DELETE` disconnects.
- `/google/start` and `/google/callback` run the Google consent flow (hidden from the API schema).
- The refresh token is stored in Secrets Manager under `GOOGLE_TOKEN_SECRET_PREFIX`; only its ARN is in `comms.user_connections`.
- The callback refuses a grant from a different Google account or with missing scopes.
- Consent asks for Gmail and Calendar reading plus calendar write (`calendar.events`, for Scribe). Only the two read scopes are required, so read-only grants keep working.
- `ConnectedMailboxes` is the only cross-module surface. It gives `google_workspace` a refresh token per mailbox.

A mailbox read by delegation gets a delegated row (`secret_arn` is `delegated`) once its address is in `core.users`. Connecting later takes over that row and keeps its id, so rows filed under it stay attached.

Off unless `GOOGLE_CONNECT_ENABLED=true`; every route then answers 503 `connect_disabled`.
Terraform: set `google_tokens_enabled` in `stacks/toolkit` first so the instance role may write the secrets.
