# Deployment and rollback

GitHub Actions deploys the server and infrastructure. A push to `dev` deploys
development and a push to `prod` deploys production; both can also be run by
hand. **Production has no manual approval gate.**

Only changes under `server/`, `client/`, `infrastructure/terraform/`, or the workflows
trigger a deploy. Changes to `scribe-desktop/` or `gitbook/` never
deploy anything; they have their own release steps below.

## What a deploy does

1. **Build** the Toolkit image and push it to the environment's ECR
   repository. Production builds its own image; it never promotes dev's.
2. **Detect changes.** Each stack records the commit it last deployed. Only
   stacks with changes since then are applied; a workflow or shared `tfvars`
   change applies every stack.
3. **Base**, if changed.
4. **Toolkit**: apply with the new image digest, which only *registers* a new
   bootstrap document.
5. **Migrate**: run `alembic upgrade head` on the Toolkit instance through
   SSM, with two attempts. Migrations use the database master login. The same
   step then updates the app's data-only database role. A failure stops the
   deploy before the new version is rolled out.
6. **Roll out**: run the bootstrap document, which pulls the new image and
   restarts the container. It then removes old Docker images so they can't
   fill the disk.
7. **Check**: poll `/health`, then check that `/embed.js` returns 200.
8. **PostgreSQL**, if changed, last.

A stack's deployed commit is recorded only when its steps succeed. Deploys
are never cancelled midway.

## Checks before merging

- Pull requests to `dev` and `prod` must pass the database schema check,
  which runs `./checks.sh schema` against a disposable PostgreSQL.
- `terraform-ci` validates all nine stacks, and `terraform-plan` comments
  plans on the pull request.
- Locally, run `./checks.sh` from `server/` as described in the repository's
  contributor guide.

## Standard deployment

1. Review the pull request checks and the OpenTofu plan. Investigate any
   unexpected replacement, deletion, network, IAM, or database change.
2. Merge into `dev` and watch `Deploy dev` to completion.
3. Exercise the changed workflow in development and check the logs.
4. Promote to `prod` and watch `Deploy prod` to completion.
5. Verify the affected user flow in production, and record the run.

**If a deploy fails:** don't rerun a failed apply repeatedly. Read the first
failing step, check whether infrastructure or a migration partly completed,
and inspect the logs. See `docs/runbooks/deployment-failure-and-rollback.md`.

## Change a secret

The Toolkit reads its Secrets Manager secret when the container starts, so an
edit needs no bootstrap run. Restart the container through Systems Manager, or
let the next deploy do it. Secrets Manager keeps the previous version, so a bad
edit can be moved back. The environment name and test-mode flag come from
Terraform, so the secret can't override them.

## Roll back the Toolkit

**Preferred:** revert the bad commit and push it to the branch. The normal
deploy rebuilds and rolls out the previous code, and keeps change detection
consistent.

**Fast path, when a revert can't wait:**

1. Find the last known-good production image digest from a successful deploy
   run or ECR.
2. In `infrastructure/terraform/stacks/toolkit`, plan and apply with the
   production variables **and** `-var=image_digest=<known-good digest>`.
   Production's `tfvars` holds an all-zero placeholder digest, so a plan
   without the override would point at an image that doesn't exist.
3. The apply only registers the bootstrap document. Run it on the instance
   with `aws ssm send-command`, using the stack's `bootstrap_document_name`
   output, and wait for the command to succeed.
4. Check `/health` and the affected user flow.
5. Revert the source too, or the next deploy brings the bad version back.

Before you roll back, check for pending report syncs (`tool_runs` rows with
`tool = 'report_sync'` and `status = 'running'`). Wait until there are none. Each
one succeeds or is abandoned within about 30 minutes. The older code cannot
resume them, and its sweeper fails on those rows.

Migrations only go forward; there is no automatic database rollback. Don't
run old code against a schema it doesn't understand. Use a forward fix or a
recovery plan agreed with the database owner.

## Roll back infrastructure

Revert the change, review a fresh plan, and deploy through the branch.
Escalate any plan that proposes replacing RDS, changing state, or deleting resources.

## Stacks applied by hand

`account`, `peering`, `scribe-updates`, `skills-feed`, `assets`, and
`engine-frontend` span environments, so no deploy applies them. An operator plans and applies them from their stack
folders after review. Apply `engine-frontend` before the first engine deploy.
Apply `assets` again after changing a bulk-upload field, so its templates match.

## Release the Engine

The Engine has its own steps, including the first release of the live Engine. See
[Release the Engine](release-the-engine.md).

## Release WusoolScribe

1. Bump the version in `tauri.conf.json`, `package.json`, and `Cargo.toml`
   (with `Cargo.lock`) in a pull request. The workflow checks they agree.
2. Run the `scribe-release` workflow: `dev` releases the separate
   **WusoolScribe Dev** app (dev server), `stable` releases **WusoolScribe**
   (production).
3. The workflow builds for Apple silicon, signs the update, uploads it and
   `latest.json`, and invalidates CloudFront.

From 0.9.0, Scribe sends the person's session. The server accepts the old
desktop key until `DESKTOP_API_KEY_ACCEPTED_UNTIL`; release 0.9.0 before then.

**Roll back** by restoring the previous version of `latest.json` in the update
bucket, which keeps old versions for 90 days, then invalidating CloudFront.

## Release the Sanity Studio

The Studio lives in the website repository (`studio/`) and deploys from there with
`npx sanity deploy`. Production needs a Sanity webhook pointing at its
`/reports/webhooks/sanity` endpoint, signed with the secret held in its Toolkit secret.
The Free plan has no webhook slot left for dev, so run `backfill_report_pdfs.py` there
instead. The module's `DEPLOYMENT.md` has the full setup.
