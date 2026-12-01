# Update the Claude skill

Staff publish reports and Insights articles with the `wusool-content` Claude skill. They
install a small loader skill once. On every run, the loader downloads the real instructions
from the skills feed: an S3 bucket behind CloudFront. Changing the skill means changing the
files in that bucket. Staff never need a new zip.

Everything below lives in the [wusool-capital/wusool-infra](https://github.com/wusool-capital/wusool-infra) repository.

```
.claude/skills/wusool-content/*.md  --(push to prod)-->  S3 skills/wusool-content/
                                                              |  (private, CloudFront OAC)
Claude code tool  --curl-->  https://d2f79t30q3y6bu.cloudfront.net/skills/wusool-content/*.md
```

| Piece | Where in `wusool-infra` |
| --- | --- |
| Skill files | `.claude/skills/wusool-content/` |
| Publish workflow | `.github/workflows/skills-publish.yml` |
| Bucket, CloudFront, publish role | `infrastructure/terraform/stacks/skills-feed` |
| Loader skill (what staff install) | `docs/internal/skill-loader/wusool-content/SKILL.md` |

## Update the skill files

This is the normal path. The workflow writes the bucket, so nobody touches S3 by hand.

1. In [wusool-capital/wusool-infra](https://github.com/wusool-capital/wusool-infra), create a branch from `dev` and edit the files in
   `.claude/skills/wusool-content/`. To add a file, create a new `.md` there. The manifest lists
   it automatically.
2. Open a pull request to the `dev` branch of `wusool-infra`. Then tell the tech team
   (tech@wusoolcapital.com), with the pull request link and what changed.

The tech team does the rest:

3. Merge the pull request once checks pass, then promote `dev` to `prod`. The push to `prod`
   runs **Skills publish**, which:
   - checks that the five core files (`SKILL.md`, `reference.md`, `reports.md`, `insights.md`,
     `blog-worthiness.md`) exist and aren't empty;
   - syncs every `*.md` to `s3://<bucket>/skills/wusool-content/` with `--delete`, so a file
     removed from the folder is removed from the feed;
   - uploads `manifest.txt`, the list of files the loader downloads.
4. Check the run passed under **Actions → Skills publish** in `wusool-infra`.
5. Check the feed:

   ```bash
   curl -s https://d2f79t30q3y6bu.cloudfront.net/skills/wusool-content/manifest.txt
   curl -s https://d2f79t30q3y6bu.cloudfront.net/skills/wusool-content/SKILL.md | head
   ```

CloudFront caching is off, so staff get the change on their next run in a new chat.

To publish again without a change, run **Skills publish** by hand from the `prod` branch.

## Update the S3 bucket by hand

Use this only when the workflow can't run, for example during a GitHub outage. The next push
to `prod` that touches the skill files syncs the repository with `--delete`. Make the same
change in the repository too, or it is overwritten.

You need the `WusoolAdmin` or `WusoolDeveloper` AWS role.

1. Sign in and find the bucket name:

   ```bash
   aws sso login
   cd infrastructure/terraform/stacks/skills-feed
   tofu init && BUCKET=$(tofu output -raw skills_bucket_name)
   cd -
   ```

   The bucket name is also `SKILLS_BUCKET` in `skills-publish.yml`.
2. From the `wusool-infra` repository root, sync the folder with the same options as the workflow:

   ```bash
   aws s3 sync .claude/skills/wusool-content "s3://$BUCKET/skills/wusool-content" \
     --delete --exclude "*" --include "*.md" \
     --content-type "text/markdown; charset=utf-8"
   ```

3. Upload the manifest:

   ```bash
   ls .claude/skills/wusool-content/*.md | xargs -n1 basename > manifest.txt
   aws s3 cp manifest.txt "s3://$BUCKET/skills/wusool-content/manifest.txt" \
     --content-type "text/plain; charset=utf-8"
   rm manifest.txt
   ```

4. Check the feed with the `curl` commands above.

Never sync an empty or renamed folder: `--delete` would empty the feed, and every staff run
would stop with "couldn't load the latest instructions".

## Roll back

- **Usual way:** revert the change on `prod`. The workflow publishes the old files.
- **Fast way:** the bucket keeps old versions for 90 days. With an AWS role, restore one file:

  ```bash
  aws s3api list-object-versions --bucket "$BUCKET" \
    --prefix skills/wusool-content/SKILL.md
  aws s3api copy-object --bucket "$BUCKET" \
    --key skills/wusool-content/SKILL.md \
    --copy-source "$BUCKET/skills/wusool-content/SKILL.md?versionId=<version-id>"
  ```

  The CI role can't list versions, so this needs a person. Revert the repository as well.

## Change the loader

Staff must install the loader again only when its `name`, `description` or the CloudFront
domain changes. Then zip `docs/internal/skill-loader/wusool-content` from `wusool-infra` (keep the folder name
`wusool-content`) and send it to staff, or upload it as the organization's skill. See
[Publish in Sanity](../user-guide/publish-in-sanity.md#one-time-setup-for-each-person-about-5-minutes)
for the staff steps.

## Security

The files are readable by anyone with the URL. They hold instructions, not secrets. What
matters is who can write: the skill steers what staff's Claude does with Sanity publish access.

- The publish role trusts only `skills-publish.yml` running on `prod`, which depends on `prod`
  being branch-protected.
- The role can write only under `skills/`.
- Changing the bucket or CloudFront is a Terraform change to `stacks/skills-feed`, applied by
  hand like `scribe-updates`.

More detail: `docs/internal/dev/SKILLS_FEED.md`.
