# Partial backend: one directory, one state. This stack serves one feed of
# staff skill files, not a per-environment resource - same convention as
# stacks/scribe-updates.
#
#   tofu init -reconfigure \
#     -backend-config=bucket=wusool-tfstate \
#     -backend-config=region=me-central-1 \
#     -backend-config=key=wusool/shared/skills-feed/terraform.tfstate \
#     -backend-config=use_lockfile=true -backend-config=encrypt=true
terraform {
  backend "s3" {}
}
