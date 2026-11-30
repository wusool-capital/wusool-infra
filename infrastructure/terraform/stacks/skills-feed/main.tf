# Feed of staff skill files (today: wusool-content) behind CloudFront. A tiny
# stub skill in Claude fetches the current instructions from here on every
# run, so a skill change no longer needs a new zip sent to staff. See
# docs/internal/dev/SKILLS_FEED.md.
#
# The files are readable by anyone with the URL, by design - they hold
# instructions, not secrets. The bucket stays private/OAC-only so there is one
# cache/log surface. What matters is WHO CAN WRITE: whoever can write here
# steers what staff's Claude does with Sanity publish access, so only the
# prod-branch publish workflow may.

data "aws_caller_identity" "current" {}

data "aws_iam_openid_connect_provider" "github" {
  url = "https://token.actions.githubusercontent.com"
}

resource "aws_s3_bucket" "skills" {
  bucket        = "${var.project}-skills-feed-${data.aws_caller_identity.current.account_id}"
  force_destroy = false
}

resource "aws_s3_bucket_public_access_block" "skills" {
  bucket                  = aws_s3_bucket.skills.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "skills" {
  bucket = aws_s3_bucket.skills.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# A bad skill push is rolled back by restoring the previous object version.
resource "aws_s3_bucket_versioning" "skills" {
  bucket = aws_s3_bucket.skills.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "skills" {
  bucket     = aws_s3_bucket.skills.id
  depends_on = [aws_s3_bucket_versioning.skills]

  rule {
    id     = "expire-noncurrent-versions"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = 90
    }
    # --delete syncs leave delete markers; clear them once no versions remain.
    expiration {
      expired_object_delete_marker = true
    }
  }
}

resource "aws_cloudfront_origin_access_control" "skills" {
  name                              = "${var.project}-skills-feed"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

data "aws_cloudfront_cache_policy" "disabled" {
  name = "Managed-CachingDisabled"
}

# No caching: the files are tiny and staff must never run stale instructions.
resource "aws_cloudfront_distribution" "skills" {
  enabled      = true
  comment      = "Staff skill files for Claude"
  price_class  = var.cloudfront_price_class
  http_version = "http2and3"

  origin {
    domain_name              = aws_s3_bucket.skills.bucket_regional_domain_name
    origin_id                = "s3-skills"
    origin_access_control_id = aws_cloudfront_origin_access_control.skills.id
  }

  default_cache_behavior {
    target_origin_id       = "s3-skills"
    allowed_methods        = ["GET", "HEAD"]
    cached_methods         = ["GET", "HEAD"]
    viewer_protocol_policy = "redirect-to-https"
    compress               = true
    cache_policy_id        = data.aws_cloudfront_cache_policy.disabled.id
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = true
  }
}

data "aws_iam_policy_document" "bucket" {
  statement {
    sid       = "AllowCloudFrontRead"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.skills.arn}/*"]

    principals {
      type        = "Service"
      identifiers = ["cloudfront.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "AWS:SourceArn"
      values   = [aws_cloudfront_distribution.skills.arn]
    }
  }
}

resource "aws_s3_bucket_policy" "skills" {
  bucket = aws_s3_bucket.skills.id
  policy = data.aws_iam_policy_document.bucket.json
}

# Publish role - this bucket only. Pinned to pushes on the prod branch and to
# the one workflow file; unlike scribe's workflow_dispatch release, a push
# trigger lets the branch claim carry the gate (needs prod branch protection).
data "aws_iam_policy_document" "publish_trust" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [data.aws_iam_openid_connect_provider.github.arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:${var.github_repo}:ref:refs/heads/prod"]
    }

    condition {
      test     = "StringLike"
      variable = "token.actions.githubusercontent.com:job_workflow_ref"
      values   = ["${var.github_repo}/.github/workflows/skills-publish.yml@*"]
    }
  }
}

resource "aws_iam_role" "gha_skills_publish" {
  name               = "${var.project}-gha-skills-publish"
  description        = "GitHub Actions: publish staff skill files to the skills feed."
  assume_role_policy = data.aws_iam_policy_document.publish_trust.json
}

# Delete is needed because the workflow syncs with --delete, so a file removed
# from the repo disappears from the feed. Versioning keeps it recoverable.
resource "aws_iam_role_policy" "gha_skills_publish" {
  name = "${var.project}-gha-skills-publish"
  role = aws_iam_role.gha_skills_publish.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "PublishSkills"
        Effect   = "Allow"
        Action   = ["s3:PutObject", "s3:DeleteObject"]
        Resource = "${aws_s3_bucket.skills.arn}/skills/*"
      },
      {
        Sid      = "ListBucket"
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = aws_s3_bucket.skills.arn
      }
    ]
  })
}
