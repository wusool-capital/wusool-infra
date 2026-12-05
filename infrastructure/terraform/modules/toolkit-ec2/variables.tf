variable "project" {
  description = "Project name used in resource names and log paths."
  type        = string
}

variable "environment" {
  description = "Environment name (dev, prod)."
  type        = string
}

variable "vpc_id" {
  description = "VPC ID where the instance will be created."
  type        = string
}

variable "subnet_id" {
  description = "Subnet ID for the EC2 instance (public subnet)."
  type        = string
}

variable "key_name" {
  description = "Name of an existing EC2 key pair for SSH access. Leave empty when using SSM only."
  type        = string
  default     = ""
}

variable "instance_type" {
  description = "EC2 instance type. t2.micro is the AWS Free Tier instance guaranteed available in every region (t3.micro is the fallback where t2.micro isn't offered)."
  type        = string
  default     = "t2.micro"
}

variable "root_volume_size" {
  description = "Root EBS volume size in GiB. 30 GiB gp2/gp3 is covered by the AWS Free Tier."
  type        = number
  default     = 20
}

variable "ssh_cidr_blocks" {
  description = "CIDR blocks allowed to SSH into the instance. Leave empty to rely on SSM Session Manager only."
  type        = list(string)
  default     = []
}

variable "web_cidr_blocks" {
  description = "CIDR blocks allowed to reach HTTP/HTTPS (Slack's Events API needs to reach this instance)."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "apps" {
  description = "One entry per bot service hosted on this instance. Each gets its own Caddy virtual host (subdomain), Docker Compose service, and Secrets Manager secret; all run on the same EC2 instance behind the same Elastic IP."
  type = list(object({
    # Short slug used as the docker-compose service name, the Caddy access-log
    # filename, and the CloudWatch log-stream suffix.
    name = string
    # Full ECR image reference INCLUDING the digest, e.g.
    # "<account>.dkr.ecr.<region>.amazonaws.com/wusool-<env>/toolkit@sha256:...".
    # Pinned by digest, never a mutable tag - the whole point of this module
    # is that "what's deployed" is an explicit, reviewable value, not whatever
    # a branch happened to resolve to at boot time (the previous git-clone
    # design's failure mode).
    image = string
    # Secrets Manager secret ID/ARN holding this app's runtime secrets:
    # slack_bot_token, slack_signing_secret, database_url, and an optional
    # env map of extra overrides. github_token is no longer read - nothing on
    # this instance clones a repository anymore.
    app_secret_id = string
    # Public HTTPS URL for this app (used as its Slack Request URL host).
    # Empty derives an sslip.io hostname from the shared Elastic IP, prefixed
    # with `name`.
    public_url = optional(string, "")
    # Additional hostnames Caddy serves from this SAME container, appended as
    # extra site addresses on this app's one site block. Use this when a
    # second audience needs its own hostname but not its own process — the
    # lead-magnet tools are routers and static files inside the toolkit
    # image, not a separate service.
    #
    # DNS for every name here MUST already resolve to this instance's Elastic
    # IP before apply: Caddy orders a certificate per site address at config
    # load, and a failing HTTP-01 burns Let's Encrypt's five-failures-per-
    # hostname-per-hour budget, then backs off well past the point DNS is
    # fixed.
    extra_hostnames = optional(list(string), [])
  }))

  validation {
    condition     = length(var.apps) > 0
    error_message = "At least one app must be configured."
  }
  validation {
    condition     = length(distinct([for a in var.apps : a.name])) == length(var.apps)
    error_message = "Each app's name must be unique."
  }
}

variable "secrets_manager_secret_arns" {
  description = "Secrets Manager secret ARNs the instance role can read (normally just app_secret_id's ARN)."
  type        = list(string)
  default     = []
}

variable "google_tokens_enabled" {
  description = "Let the instance role keep people's Google refresh tokens under /<project>/<environment>/google-tokens/. Turn on with GOOGLE_CONNECT_ENABLED."
  type        = bool
  default     = false
}

variable "alarm_topic_arn" {
  description = "SNS topic ARN receiving EC2 alarms; empty disables alarm actions."
  type        = string
  default     = ""
}

variable "us_east_1_alarm_topic_arn" {
  description = "us-east-1 twin of alarm_topic_arn, required for the Route 53 reachability alarm — PutMetricAlarm rejects an AWS/Route53 alarm whose action ARN is in a different region from the alarm itself (learned from a live apply failure, not documented). Empty disables that alarm's actions."
  type        = string
  default     = ""
}

variable "aws_region" {
  description = "AWS region the app calls Bedrock in (passed through as AWS_REGION)."
  type        = string
  default     = "eu-central-1"
}

variable "ami_id" {
  description = "AMI to launch. Pinned explicitly (H1) — see main.tf's comment above the removed data source for why. Set this to the AMI currently running before changing anything else, then treat any change to it as a deliberate, reviewed upgrade."
  type        = string
}

variable "ecr_repository_arn" {
  description = "ARN of the ECR repository apps' images are pulled from. Scopes this instance's pull permission to just that repo."
  type        = string
}

variable "interactions_sync_alarm" {
  description = "Create the stale Attio-sync alarm (prod only). Leave false until the engine writes to Attio, or it alarms at once. It assumes write mode on and a poll interval of at most 20 minutes."
  type        = bool
  default     = false
}
