# ==============================================================================
# OpenTofu / Terraform Outputs
# ==============================================================================

output "aws_region" {
  description = "AWS リージョン"
  value       = var.aws_region
}

output "aws_profile" {
  description = "AWS CLI プロファイル名"
  value       = var.aws_profile
}

output "website_url" {
  description = "Web アプリケーションアクセス URL"
  value       = var.enable_custom_domain && var.domain_name != "" ? "https://${var.domain_name}" : "https://${aws_cloudfront_distribution.main.domain_name}"
}

output "cloudfront_distribution_id" {
  description = "CloudFront ディストリビューション ID"
  value       = aws_cloudfront_distribution.main.id
}

output "cloudfront_domain_name" {
  description = "CloudFront ドメイン名"
  value       = aws_cloudfront_distribution.main.domain_name
}

output "cname_records_to_register" {
  description = "DNS (Value Domain 等) に登録すべき CNAME レコード (ACM 検証用 ＆ Web ルーティング用)"
  value = {
    acm_validation = [
      for dvo in try(aws_acm_certificate.cert[0].domain_validation_options, []) : {
        name  = dvo.resource_record_name
        type  = dvo.resource_record_type
        value = dvo.resource_record_value
      }
    ]
    website_routing = var.domain_name != "" ? {
      name  = var.domain_name
      type  = "CNAME"
      value = aws_cloudfront_distribution.main.domain_name
    } : null
  }
}

output "cognito_user_pool_id" {
  description = "Cognito User Pool ID"
  value       = var.enable_cognito ? aws_cognito_user_pool.main[0].id : ""
}

output "cognito_user_pool_client_id" {
  description = "Cognito User Pool Client ID"
  value       = var.enable_cognito ? aws_cognito_user_pool_client.client[0].id : ""
}

output "cognito_login_url" {
  description = "Cognito Managed Login (パスワードレス) ログイン URL"
  value = var.enable_cognito ? (
    "https://${aws_cognito_user_pool_domain.main[0].domain}.auth.${var.aws_region}.amazoncognito.com/login?client_id=${aws_cognito_user_pool_client.client[0].id}&response_type=code&scope=email+openid+profile&redirect_uri=${urlencode(var.enable_custom_domain && var.domain_name != "" ? "https://${var.domain_name}/oauth2/callback" : "https://${aws_cloudfront_distribution.main.domain_name}/oauth2/callback")}"
  ) : ""
}

output "static_bucket_name" {
  description = "S3 静的アセットバケット名"
  value       = aws_s3_bucket.static.id
}

output "reports_bucket_name" {
  description = "S3 週次レポート & 通知ログバケット名"
  value       = aws_s3_bucket.reports.id
}

output "weekly_reporter_function_name" {
  description = "週次サマリーレポート Lambda 関数名"
  value       = aws_lambda_function.weekly_reporter.function_name
}

output "incident_handler_function_name" {
  description = "インシデント通知 & 自己治癒 Lambda 関数名"
  value       = aws_lambda_function.incident_handler.function_name
}

output "github_oidc_role_arn" {
  description = "GitHub Actions 用 OIDC IAM ロール ARN"
  value       = length(aws_iam_role.github_actions) > 0 ? aws_iam_role.github_actions[0].arn : ""
}

output "roles_anywhere_profile_arn" {
  description = "Roles Anywhere プロファイル ARN"
  value       = aws_rolesanywhere_profile.main.arn
}

output "roles_anywhere_role_arn" {
  description = "Roles Anywhere IAM ロール ARN"
  value       = aws_iam_role.roles_anywhere.arn
}

output "roles_anywhere_trust_anchor_arn" {
  description = "Roles Anywhere Trust Anchor ARN"
  value       = aws_rolesanywhere_trust_anchor.main.arn
}

output "ecr_repository_url" {
  description = "ECR コンテナイメージリポジトリ URL"
  value       = aws_ecr_repository.app.repository_url
}

output "ecs_cluster_name" {
  description = "ECS クラスター名"
  value       = aws_ecs_cluster.main.name
}

output "ecs_service_name" {
  description = "ECS サービス名"
  value       = aws_ecs_service.app.name
}

output "alb_dns_name" {
  description = "Application Load Balancer DNS 名"
  value       = aws_lb.main.dns_name
}

output "lambda_canary_prober_name" {
  description = "Name of the Canary Prober Lambda function"
  value       = aws_lambda_function.canary_prober.function_name
}

output "canary_event_rule_name" {
  description = "Name of the EventBridge rule for synthetic canary checks"
  value       = aws_cloudwatch_event_rule.canary_hourly.name
}
