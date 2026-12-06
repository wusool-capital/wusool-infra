# Wusool Engine API

The Engine's pages call the Toolkit's `/api/v1` routes through the Engine Worker.
This page covers sign-in, the routes, and how errors, edits and retries behave.
The pages themselves are in [Wusool Engine frontend](engine-frontend.md).

## Sign-in and routes

* A person signs in with Google and carries the `engine_session` cookie.
  `GET /api/v1/auth/google/login` sends them to Google, and
  `/api/v1/auth/google/callback` checks the ID token (Workspace domain, verified email),
  then sets the signed cookie. It needs `ENGINE_SESSION_SECRET` and `GOOGLE_OAUTH_CLIENT_ID`
  on the Toolkit. The secret and the client secret live in Secrets Manager. A request with
  no valid cookie gets a 401, and the Toolkit ignores any Cloudflare Access header.
  `ENGINE_SIGN_IN_EXTRA_EMAILS` lists outside addresses admitted as well, for dev testers.
  Production ignores it (`APP_ENV=production`). Each still needs an active `users` row.
* The email in the session must match an active row in `users`. The row is
  checked on every request, so a suspended person is locked out at once. The same
  name at `@wusoolcapital.com` and `@dopaminecap.com` is one person (`ENGINE_EMAIL_DOMAINS`). An unknown email gets a
  403. There are no roles yet, so every active team member can use the Engine. A
  permission a route needs is logged when missing, but not yet refused.
* Until `ENGINE_SESSION_SECRET` is set, `/api/v1` answers 503.
* `connections` serves `/api/v1/connections/google`. `GET` shows whether the signed-in person
  connected Gmail and Calendar, and `DELETE` disconnects and revokes the grant. The hidden
  `/google/start` and `/google/callback` routes run Google's consent screen and return to
  `/profile?google=<result>`. They answer 503 `connect_disabled` until `GOOGLE_CONNECT_ENABLED`
  is on. The callback refuses a different Google account and a grant missing either scope.
* `crm` serves `/api/v1/buyer-roles`, `/api/v1/seller-roles`, and the organization and
  person look-ups at `/api/v1/organizations` and `/api/v1/people`. Adding a buyer or
  seller uses the same Attio-first write as Slack's `/add-buyer` and `/add-seller`.
  A duplicate domain is refused, and the HQ is picked from Attio's list of countries.
* `GET /api/v1/organizations?q=` and `GET /api/v1/people?q=` back the organization and
  person search boxes. Both return cursor pages of 25 by default, at most 100. `q` must
  match every word of the name, ignoring case.
* `engine` serves the page payloads, `/api/v1/views/buyers` and
  `/api/v1/views/sellers`. Filters, search and order run on the Toolkit. Pages hold
  up to 100 rows, and the "Show more" button loads the next page.

## Edits and errors

* An edit needs the row's `ETag` in `If-Match`. If someone else changed the row,
  the Toolkit refuses it with 412. The check is not atomic with the write, and an
  Attio webhook echo can also change the version. Errors use the RFC 9457 problem
  format. Common codes:

| Status | Code | Meaning |
| --- | --- | --- |
| 428 | `if_match_required` | The edit sent no `If-Match`. |
| 412 | `stale_version` | The row or profile changed since it was loaded. Reload and apply again. |
| 409 | `buyer_exists`, `seller_exists` | The company already holds that role. |
| 409 | `profile_unavailable` | The signed-in person has no team profile to edit. |
| 409 | `request_in_progress` | A request with the same `Idempotency-Key` is still running. |
| 422 | `idempotency_key_reused` | The key was used for a different request. |
| 422 | `invalid_fields` | A value fails its field's options or type. |
| 502 | `partial_write` | Attio saved and Postgres did not. `landed` names what saved. |

* A write goes to Attio first, then Postgres, and is recorded in `command_runs`
  as `engine`. If Attio saves but Postgres fails, the Toolkit returns `partial_write`
  and the edit can be retried.
* `POST /api/v1/buyer-roles` and `POST /api/v1/seller-roles` take an optional
  `Idempotency-Key` header of up to 255 characters. A retry with the same key returns
  the role the first request created, with its first status, and writes nothing. A
  retry that arrives while the first request is still running gets 409. A failed first
  request frees its key, so the client can try again. If the Toolkit stops partway
  through a request, the key frees itself after 5 minutes.

## Profile and sign-out

* `GET /api/v1/me` returns the signed-in person's name, title, WhatsApp number, time zone,
  roles and permissions. `PATCH /api/v1/me` changes the fields sent, and needs `If-Match`
  with the `ETag` from `GET`, like an edit. Full name and time zone cannot be cleared.
  WhatsApp must be an international number, and time zone an IANA name, such as
  `Asia/Dubai`.
* `POST /api/v1/auth/logout` clears the session cookie and returns
  `/signed-out?reason=signed_out`. A refused sign-in lands on `/signed-out?reason=…`, the
  Worker's sign-in page with the reason shown. A visitor with no session is sent to
  `/sign-in?next=…` first.
