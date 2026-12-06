# stacks/base — prod
project     = "wusool"
environment = "prod"
aws_region  = "eu-central-1"

vpc_cidr                     = "10.20.0.0/16"
public_subnet_cidr           = "10.20.1.0/24"
private_subnet_cidr          = "10.20.2.0/24"
database_private_subnet_cidr = "10.20.3.0/24"

alert_email = "raoof@azmora.ai"

# AWS Chatbot -> #infra-alerts, shared with dev (workspace: Azmora)
slack_team_id    = "T0BAE254789"
slack_channel_id = "C0C0E16U0HH"

# stacks/toolkit — prod (shared network/bedrock settings)
key_name = ""
# The prod instance is live (create_instance below), so this AMI is in use.
# Review any change to it deliberately.
toolkit_ami_id  = "ami-0ae7d073c75a47c24"
ssh_cidr_blocks = []
web_cidr_blocks = ["0.0.0.0/0"]
# Toolkit's matching-engine invokes these models for extraction. Also covers
# the meetings module's summarization calls (Claude entries).
enable_bedrock = true
bedrock_models = [
  { model_id = "anthropic.claude-sonnet-4-6", region = "eu-central-1", inference_profile_id = "eu.anthropic.claude-sonnet-4-6" },
  { model_id = "anthropic.claude-haiku-4-5-20251001-v1:0", region = "eu-central-1", inference_profile_id = "eu.anthropic.claude-haiku-4-5-20251001-v1:0" },
  { model_id = "qwen.qwen3-235b-a22b-2507-v1:0", region = "eu-central-1" },
]

# stacks/toolkit — prod
# The prod compute instance is now live (2026-08-17) — deliberately switched
# on, not a side effect of this migration. key_name and enable_bedrock are
# set in the shared block above, so not repeated here (a duplicate key is a
# parse error).
create_instance = true
public_url      = ""

# The lead-magnet tools' own hostname, served by the same container (see
# stacks/toolkit/main.tf's apps entry). The Cloudflare A record must exist
# and resolve to the toolkit Elastic IP BEFORE this applies — Caddy orders a
# certificate per site address at config load. Keep it grey-cloud (DNS only):
# proxied, Cloudflare's edge caches embed.js past its 60s TTL and every
# rollback needs a manual purge.
toolkit_extra_hostnames = ["tools.wusoolcapital.com"]

# t2.micro's 1GB already hosts the Slack bot; the lead-magnet tools add
# static serving plus Bedrock/Firecrawl calls next to Bolt's 3s ack budget.
# t2.micro also hit InsufficientInstanceCapacity in eu-central-1a on
# 2026-08-19 (see envs/dev.tfvars). Applying this is an in-place
# stop/modify/start — the Slack bot is down 1-3 minutes, so not during
# business hours.
toolkit_instance_type = "t3.small"

# image_digest here is a placeholder, not a live value: deploy-prod.yml
# always overrides it with the freshly-built image's real digest via
# `-var=image_digest=...` (see _deploy.yml). This value only matters for a
# manual `tofu apply` without CI, which nobody does against prod.
image_digest = "sha256:0000000000000000000000000000000000000000000000000000000000000000"

# stacks/postgres — prod
# sg-0684b8cf83abfd065 = wusool-scribe-instance. Cross-VPC (dev -> prod),
# reachable only via the wusool-dev-to-prod peering connection + its routes
# (stacks/peering) — see wusool-scribe's WUSOOL_INFRA_PROD_DB_ACCESS.md.
extra_allowed_security_group_ids = ["sg-0684b8cf83abfd065"]

# RDS-managed master secret for wusool-prod-postgres (see dev.tfvars).
toolkit_db_master_secret_arn = "arn:aws:secretsmanager:eu-central-1:030179310793:secret:rds!db-96c622e2-a467-437e-9cd9-167fa7744501-Iqbmlq"

# AZM-183: Postgres 18 with pg_cron, in place, like dev. apply_immediately means
# the upgrade starts the moment this reaches the `prod` branch.
engine_version              = "18"
allow_major_version_upgrade = true
apply_immediately           = true
enable_pg_cron              = true

# The interactions engine writes to Attio every 15 minutes; alarm after 30 minutes of silence.
interactions_sync_alarm = true

# AZM-187: lets the Toolkit keep people's Google refresh tokens in Secrets Manager.
google_tokens_enabled = true
