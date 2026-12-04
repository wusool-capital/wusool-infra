# identity

Who is signed in to the Engine and what they may do. It owns sign-in through
Cloudflare Access and the profile routes. Roles, permissions and the shared
write and Idempotency-Key dependencies are added here in Phase 1, per the
go-live plan's API design.

## Endpoints (`/api/v1`)

| Method and path | Engine function |
| --- | --- |
| `GET /me` | `getCurrentUser` |

- **Sign-in.** `require_user` (exported as `CurrentUser`) reads the
  `Cf-Access-Jwt-Assertion` token Cloudflare Access adds, and `auth` verifies
  it. The token's email must match an active `users` row. A bad token gets 401,
  an unknown email 403, and a server with no `CF_ACCESS_TEAM_DOMAIN` and
  `CF_ACCESS_ENGINE_AUD` 503. Every `/api/v1` route in other modules depends on
  `CurrentUser`.
- **Errors.** Every error is an RFC 9457 problem from
  `utilities/api/problems.py`, the same shape every `/api/v1` module uses.

## Layout

`domain/` (`SignedInUser`), `application/` (`IdentityService` and the users
port), `persistence/` (the `users` reader), `api/` (the sign-in dependency,
schemas and router).

## Dependencies

`auth` (root exports only), `utilities`. `crm` and `engine` depend on
`identity`, never the other way round.
