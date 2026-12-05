# Wusool Engine frontend

## What it does

The Wusool Engine is the advisors' internal app. The Buyers and Sellers pages
read and write live Toolkit data. Every other tab is a prototype on invented
demo data. It lives in the `engine-frontend/` folder and is served
from Cloudflare Workers.

There are two copies. **engine-dev.wusoolcapital.com** reads the dev Toolkit and
is for testing. **engine.wusoolcapital.com** is the live Engine, and it reads the
production Toolkit, so its edits change the real CRM.

## How it is hosted

1. The app is a single-page React app. `npm run build` writes static files to
   `engine-frontend/build/client`, and the Worker serves them: `wusool-engine-dev` for dev and
   `wusool-engine-prod` for the live Engine. A path that is not a file returns `index.html`,
   so reloads work.
2. Sign in with Google is the target gate. When the Worker's `GOOGLE_SIGN_IN` variable is
   `true`, a visitor without a valid `engine_session` cookie gets the sign-in page at
   `/sign-in` and no app file. Its "Sign in with Google" button opens the Toolkit's Google
   login and keeps the page they asked for in `next`. The Worker serves this page; only its
   own files in `public/sign-in/` are public (decision 0010). The Worker checks the cookie with its `SESSION_SECRET`, which must
   equal the Toolkit's `ENGINE_SESSION_SECRET`. It answers 503 if the secret is missing.
   engine-dev uses Google sign-in alone: its Access app is removed.
   The Sign out button beside the person's name calls `POST /api/v1/auth/logout`, which clears
   the cookie, then opens the sign-in page with "You are signed out.". Where Access is still the gate, it opens
   Access's logout page instead.
3. The live Engine still uses Cloudflare Access until its Google sign-in is on. A visitor enters an
   `@wusoolcapital.com` or `@dopaminecap.com` address, Access emails a one-time
   code, and the sign-in lasts 24 hours. Other addresses get no code. The Toolkit
   then needs the same address on an active Attio member.
4. A small Worker script serves the app and forwards `/api/v1/*` to the Toolkit
   from the server side. The browser only talks to the Engine hostname, so there
   is no CORS and no cross-site cookie. The Worker's `TOOLKIT_ORIGIN` variable
   in `wrangler.jsonc` names the Toolkit.
5. The custom hostname is the only public address. The `workers.dev` address
   and Worker preview URLs are switched off in `engine-frontend/wrangler.jsonc`,
   because Access does not cover them.

## The Engine pages

The API behind these pages, including sign-in and the error codes, is in
[Wusool Engine API](engine-api.md).

* The edit form has two sections: Buyer or Seller details, then Company details (a new record
  starts with the company). The company's sector and HQ country are editable. A buyer's target
  vertical is read only. Attio has no seller role sector, so a seller shows the company's. The
  Sellers list uses the role's sector, or the company's when it has none.
* The edit form covers every field Slack's edit commands change, including HQ country. Option
  lists come from Attio, and open to selling is the exact appetite signal.
* A web address in the drawer is a link that opens in a new tab, shortened to its domain.
* The record drawer shows the same extra fields as the Edit form, read only, and leaves out
  any field with no value. They load from the single-record read when the drawer opens.
* Range filters (check size, EBITDA, revenue) are a two-handle slider with named steps
  from Any to $1B+. The URL keeps the range in millions of dollars, such as `checkSize=0.2-5`.
* Counts, filter options and the team list come with the first page of a list.
  "Show more" pages carry rows only.
* On the live Engine, a removed person can keep an Access session for up to 24 hours. On engine-dev,
  a suspended person is locked out on the next request.

## How it deploys

* **Pull requests** into `dev` or `prod` that touch `engine-frontend/` or the
  Toolkit's Engine modules run `Engine quality (required)`. It runs typecheck, a
  check that the generated API client matches the Toolkit's OpenAPI spec, and build.
* **Merging to `dev`** runs `deploy-engine.yml` with `VITE_DATA=live`: checks,
  build, `wrangler deploy`, then a gate check. The hostname must redirect to a
  sign-in, Access or Google. `/api/v1/me` must answer with an Access redirect or a 401.
  The run fails if either is open.
  Local work and tests use `VITE_DATA=demo`, the default.
* **Merging to `prod`** runs the same workflow for the live Engine, with
  `wrangler deploy --env production`, the `engine-prod` GitHub environment and the
  `engine.wusoolcapital.com` check.
* The Cloudflare deploy token is in AWS Secrets Manager. The job reads it
  through a GitHub OIDC role. The role only trusts `deploy-engine.yml` on `dev`
  with the `engine-dev` environment, or on `prod` with `engine-prod`. GitHub holds
  no Cloudflare secret.
* Each deploy job stays off until its repository variable is `true`:
  `ENGINE_ACCESS_APPLIED` for dev and `ENGINE_PROD_ACCESS_APPLIED` for the live Engine.

## Access stack

The `engine-frontend` OpenTofu stack owns both Access applications, the one
policy they share, and the deploy role. It is applied by hand, with a Cloudflare
API token that can edit Access applications and policies, before the first
deploy of each environment. See
[Deployment and rollback](../operations-and-handover/deployment-and-rollback.md).

Each Access app can be switched off with `dev_access_enabled` or `prod_access_enabled`. Dev is off.

## Limits

* In live mode the nav links for demo pages are greyed out, and sign-in opens Buyers.
* In live mode, Add to deal, New sell-side lead and the owner approach are
  greyed out until mandates and outreach are connected.
* Some fields have no source column yet and show as not set: a buyer's owner, and a
  seller's owner. Their edit fields are locked.
* A buyer's type and "do not contact" flag, and a seller's notes, are read only. They come
  from the `core` schema, so they show as not set until the dual write has filled them
  (see [Dual write to the core schema](dual-write.md)). A seller's notes show the latest
  note linked to the role.
* The edit and add forms also offer every other field the Slack commands take.
  Examples are a buyer's model, deal structure and EV ceiling, a seller's sell
  timeline and margins, and a company's description and funding. The Toolkit lists
  them, and the form draws each by its kind: a select, a checklist, an amount, a
  date, yes or no, or text. Emptying a field saves it as empty in Attio. A checklist
  backed by a required column, such as sector focus, can change but not be emptied.
  Nothing is saved until you press Save to Attio.
* A buyer's geography can be edited. The Toolkit sorts the picks into Attio's
  target region and target country fields. As in Slack, a group that has values
  must keep at least one.
