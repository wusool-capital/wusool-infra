# Release the Engine

The Engine has two copies. A merge to `dev` deploys engine-dev, which reads the
dev Toolkit. A merge to `prod` deploys the live Engine at
`engine.wusoolcapital.com`, which reads the production Toolkit. Both use the
`Deploy engine` workflow.

To bring up the live Engine for the first time:

1. Apply the `engine-frontend` stack by hand. It widens the deploy role.
2. Add `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `ENGINE_SESSION_SECRET` and
   `ENGINE_PUBLIC_URL` to the `env` of `/wusool/prod/toolkit`.
3. Set the same `ENGINE_SESSION_SECRET` as `SESSION_SECRET` on the `wusool-engine-prod`
   Worker: `wrangler secret put SESSION_SECRET --env production`.
4. Create the `engine-prod` GitHub environment.
5. Promote `dev` to `prod`. `Deploy prod` rolls the Toolkit, which reads the new
   secret, and `Deploy engine` publishes the Worker. Restart the Toolkit if only the
   secret changed, because it reads secrets at startup.
6. Check three things. The hostname redirects to the sign-in page (`/sign-in`).
   `/api/v1/me` answers 401 without a session. An advisor can sign
   in and see the Buyers page.

**Roll back** the Toolkit as described in
[Deployment and rollback](deployment-and-rollback.md). To take the Engine offline,
remove the route from the Cloudflare dashboard.
