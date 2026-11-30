output "skills_bucket_name" {
  value = aws_s3_bucket.skills.id
}

output "distribution_domain_name" {
  description = "Allowlist this domain in Claude's code execution settings and put it in the stub skill."
  value       = aws_cloudfront_distribution.skills.domain_name
}

output "publish_role_arn" {
  description = "Not secret - safe to reference directly in workflow YAML."
  value       = aws_iam_role.gha_skills_publish.arn
}
