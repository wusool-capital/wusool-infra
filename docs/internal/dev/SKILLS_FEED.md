# Skills feed

Staff run the `wusool-content` skill in Claude chat. Instead of sending a new zip on every
change, staff install a small loader skill once. It downloads the current instructions from
this feed at the start of every run.

```
.claude/skills/wusool-content/*.md  --(push to prod)-->  S3 skills/wusool-content/
                                                              |  (private, CloudFront OAC)
Claude chat code tool  --curl-->  https://<domain>.cloudfront.net/skills/wusool-content/*.md
```

## Pieces

| Piece | Where |
|---|---|
| Bucket, CloudFront, publish role | `infrastructure/terraform/stacks/skills-feed` (one shared stack, not per-environment) |
| Publish workflow | `.github/workflows/skills-publish.yml`, runs on push to `prod` |
| Loader skill (the only thing staff upload) | `docs/internal/skill-loader/wusool-content/SKILL.md` |
| Real instructions | `.claude/skills/wusool-content/` |

## Security

The files are readable by anyone with the URL. They hold instructions, not secrets. The risk is
who can **write**: whoever can write here steers what staff's Claude does with Sanity publish
access.

- The publish role trusts only `repo:wusool-capital/wusool-infra:ref:refs/heads/prod` running
  `skills-publish.yml`. This depends on `prod` being branch-protected with required reviews.
- The role can write only under `skills/`. Bucket versioning keeps old versions for 90 days.
- CloudFront caching is off, so a change reaches staff on their next run.

## First-time setup

1. Apply `stacks/skills-feed` (CI plans it on PRs; apply out of band, like `scribe-updates`).
2. Paste `skills_bucket_name` and `publish_role_arn` from `tofu output` into the `env` block of
   `skills-publish.yml` (done for the stack applied 2026-11-30).
3. Put `distribution_domain_name` in the loader's `SKILL.md` (done: `d2f79t30q3y6bu.cloudfront.net`).
4. Org owner: add that domain under **Organization settings → Capabilities → Code execution →
   Additional allowed domains**.
5. Upload `docs/internal/skill-loader/wusool-content` (zipped, folder name `wusool-content`) as
   the org skill, or send it to staff once. Remove any older `wusool-content` zip first.
6. Run the workflow (`workflow_dispatch`) once so the files exist, then test in a new chat.

## Day to day

Edit `.claude/skills/wusool-content/` and promote to `prod`. Staff get it on their next run.
Re-send the loader only when its `name`, `description` or the domain changes.

## Roll back

Revert on `prod` and let the workflow run. Or an admin (not CI, whose role cannot list versions)
restores the previous object version in the bucket.

## Files and the manifest

The workflow publishes every `*.md` in `.claude/skills/wusool-content/` plus a `manifest.txt`
listing them. The loader downloads what the manifest lists, so a new file needs no loader change.
The workflow refuses to run if one of the five core files is missing, because `--delete` would
otherwise empty the feed.
