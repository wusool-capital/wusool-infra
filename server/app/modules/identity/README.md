# identity

Who is signed in to the Engine and what they may do. It owns sign-in with
Google sessions, the profile routes, permission checks, and the shared write
and `Idempotency-Key` dependencies that other modules' write routes use.
Sign-in matches an email to its other team-domain address (`ENGINE_EMAIL_DOMAINS`).

## Endpoints (`/api/v1`)

| Method and path | Engine function |
| --- | --- |
| `GET /me` | `getCurrentUser` |
| `PATCH /me` | `updateProfile` |
| `POST /auth/logout` | `logOut` |

- **Sign-in.** `require_user` (exported as `CurrentUser`) reads the signed
  `engine_session` cookie that Google sign-in sets, and `auth` verifies it. The
  email in it must match an active `users` row, checked on every request. No or
  a bad cookie gets 401, an unknown email 403, and a server with no
  `ENGINE_SESSION_SECRET` 503. Cloudflare's `Cf-Access-Jwt-Assertion` header is
  ignored. Every `/api/v1` route in other modules depends on `CurrentUser`.
- **Profile.** `GET /me` returns the signed-in person with `fullName`, `title`,
  `whatsapp`, `timeZone`, `slackUserId`, `roles` and `permissions`, read from
  `core.users`. Its `ETag` is the row's `updated_at`. Without a core row the
  profile fields are null and the lists are empty.
- **Editing the profile.** `PATCH /me` needs `If-Match` with that `ETag` (428
  without it, 412 when stale). Only the fields sent change. `fullName` and
  `timeZone` cannot be cleared. `title` and `whatsapp` can, by sending null.
  `whatsapp` is stored in E.164 form and `timeZone` must be an IANA name. A
  person with no core row gets 409 `profile_unavailable`. Each change records a
  `user.profile_updated` event with the changed field names, not their values.
- **Logout.** `POST /auth/logout` records `user.logged_out`, clears the session
  cookie and returns `{"logoutUrl": "/signed-out?reason=signed_out"}` for the Engine to open.
- **Errors.** Every error is an RFC 9457 problem. Shared shapes come from
  `utilities/api/problems.py`. `install_identity_problem_handlers` adds
  `stale_version` (412) and `profile_unavailable` (409).

## Scribe desktop sign-in (`/desktop/auth`)

Scribe opens the browser at `start`, listens on a loopback port, and trades
the one-time code for a session (RFC 8252 loopback redirect with PKCE).
`api/desktop_sign_in.py` holds the routes:

| Method and path | Purpose |
| --- | --- |
| `GET /desktop/auth/google/start?port=&state=&code_challenge=` | Browser only. Sets a signed 10-minute `scribe_signin` cookie and sends the person to Google. |
| `GET /desktop/auth/google/callback` | Browser only. Checks Google's ID token and membership. Redirects to `http://127.0.0.1:{port}/callback` with a 60-second `code`, or `error=not_member\|google_failed\|expired`, plus the app's `state`. It never redirects to any other host. |
| `POST /desktop/auth/token` | `{code, code_verifier}` returns `{session, expires_at, user: {name, email}}`. 400 `invalid_code` on a bad code or PKCE mismatch. |
| `POST /desktop/auth/refresh` | `X-Scribe-Session` returns the same shape, with a new 30-day session once the current one is past half its life. |
| `GET /desktop/auth/me` | `X-Scribe-Session` returns `{name, email}`. |

The session is an HS256 token with audience `scribe`, signed with
`ENGINE_SESSION_SECRET` and valid for `SCRIBE_SESSION_DAYS`. Separate
audiences stop an Engine cookie, a Scribe session or a login code from
standing in for another. `optional_scribe_user` and `require_scribe_user`
(exported as `OptionalScribeUser` and `ScribeUser`) re-check membership on
every request. A missing, bad or revoked session gets 401
`{"detail": {"code": "sign_in_required"}}`. In development,
`SCRIBE_DEV_SIGN_IN_EMAILS` lets the listed addresses sign in without a
Wusool account. It is ignored in production.

## Permissions

`require(Permission.X)` checks the caller's permission codes:
`profile.view_own`, `profile.edit_own`, `buyers.view`, `buyers.edit`,
`sellers.view`, `sellers.edit`, `organizations.view` and `people.view`. These
codes are not yet seeded in `ref.permissions`.

`IDENTITY_ENFORCE_PERMISSIONS` (default `false`) sets what a miss does. `false`
logs a warning and lets the request through. `true` returns 403 `forbidden`.
Keep it `false` until the role seeds exist.

## Writes and Idempotency-Key

`write_context` opens the write's transaction and gives the route a
`WriteContext`. Its `record` and `record_resource` calls write the event in
that transaction, through `events`.

`idempotency_key(scope)` reads the optional `Idempotency-Key` header. The key
is stored as `<Attio member id>:<key>` in `audit.idempotency_keys`:

- A repeat while the first request is still running gets 409 `request_in_progress`.
- The same key with a different scope gets 422 `idempotency_key_reused`.
- A repeat after the first request finished returns the resource it created,
  with the first status, and writes nothing.
- A first request that fails frees its key, so the client can retry.
- A key whose request crashed before finishing is taken over by the next repeat
  once it is 5 minutes old, so a crash never blocks the key for good.

The crm role `POST` routes use this. See the crm README.

## Settings

`IDENTITY_ENFORCE_PERMISSIONS`, listed in `server/.env.example`. Scribe sign-in reads
`SCRIBE_SESSION_DAYS`, `SCRIBE_PUBLIC_URL` and `SCRIBE_DEV_SIGN_IN_EMAILS` through `auth`.

## Layout

`domain/` (`SignedInUser`, `CoreProfile`, `ProfileChanges`, `Access`,
`Permission`, the idempotency claim), `application/` (`IdentityService` and the
users, profiles, write and idempotency ports), `persistence/` (the users reader,
profile reader and writer, and the idempotency repository), `api/` (the
dependencies, schemas, problems and router), `bootstrap.py` (the shared service
and stores).

## Dependencies

`auth` (root exports only), `events` (root exports only) and `utilities`.
`crm` and `engine` depend on `identity`, never the other way round.
