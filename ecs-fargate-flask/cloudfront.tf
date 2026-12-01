# ==============================================================================
# Amazon CloudFront Distribution (Multi-Origin: Dynamic App & S3 Static)
# ==============================================================================

# ------------------------------------------------------------------------------
# 1. Origin Access Control (OAC) 定義
# ------------------------------------------------------------------------------
# S3 静的配信用の Origin Access Control (OAC)
resource "aws_cloudfront_origin_access_control" "s3" {
  name                              = "${var.app_name}-s3-oac"
  description                       = "OAC for S3 Static Assets Bucket"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

locals {
  use_alb_https = var.enable_custom_domain && var.domain_name != ""
}

# ------------------------------------------------------------------------------
# 2. CloudFront ディストリビューション本体
# ------------------------------------------------------------------------------
resource "aws_cloudfront_distribution" "main" {
  enabled         = true
  is_ipv6_enabled = true
  comment         = "CloudFront Distribution for ${var.app_name}"
  price_class     = "PriceClass_100" # 最安 (北米・欧州・日本等)
  web_acl_id      = var.enable_waf ? aws_wafv2_web_acl.main.arn : null

  aliases = var.enable_custom_domain && var.domain_name != "" ? [var.domain_name] : []

  # CloudFront 標準アクセスログ (S3 保存)
  logging_config {
    include_cookies = false
    bucket          = aws_s3_bucket.reports.bucket_domain_name
    prefix          = "logs/cloudfront/"
  }

  # Origin 1: 動的アプリケーション (Application Load Balancer)
  # カスタムドメイン有効化後 (post-cname) は AllViewer で Host ヘッダーを転送し、追加 CNAME なしで HTTPS (https-only) 接続
  origin {
    domain_name = aws_lb.main.dns_name
    origin_id   = "DynamicAppOrigin"

    custom_origin_config {
      http_port                = 80
      https_port               = 443
      origin_protocol_policy   = local.use_alb_https ? "https-only" : "http-only"
      origin_ssl_protocols     = ["TLSv1.2"]
      origin_keepalive_timeout = 60
      origin_read_timeout      = 60
    }

    # ALB へ CloudFront 経由のアクセスであることを証明するヘッダーを付与
    custom_header {
      name  = "X-Origin-Verify"
      value = random_password.origin_verify_header.result
    }
  }

  # Origin 2: 静的アセット & ルート例外 (Amazon S3)
  origin {
    domain_name              = aws_s3_bucket.static.bucket_regional_domain_name
    origin_id                = "S3StaticOrigin"
    origin_access_control_id = aws_cloudfront_origin_access_control.s3.id
  }

  # ----------------------------------------------------------------------------
  # Ordered Cache Behaviors: S3 静的直配信 (Lambda / ECS を完全バイパス)
  # Managed-CachingOptimized: 658327ea-f89d-4fab-a63d-7e88639e58f6
  # ----------------------------------------------------------------------------

  # 1. /robots.txt
  ordered_cache_behavior {
    path_pattern           = "/robots.txt"
    target_origin_id       = "S3StaticOrigin"
    viewer_protocol_policy = "redirect-to-https"
    allowed_methods        = ["GET", "HEAD"]
    cached_methods         = ["GET", "HEAD"]
    cache_policy_id        = "658327ea-f89d-4fab-a63d-7e88639e58f6"
    compress               = true
  }

  # 2. /favicon.ico
  ordered_cache_behavior {
    path_pattern           = "/favicon.ico"
    target_origin_id       = "S3StaticOrigin"
    viewer_protocol_policy = "redirect-to-https"
    allowed_methods        = ["GET", "HEAD"]
    cached_methods         = ["GET", "HEAD"]
    cache_policy_id        = "658327ea-f89d-4fab-a63d-7e88639e58f6"
    compress               = true
  }

  # 3. /sitemap.xml
  ordered_cache_behavior {
    path_pattern           = "/sitemap.xml"
    target_origin_id       = "S3StaticOrigin"
    viewer_protocol_policy = "redirect-to-https"
    allowed_methods        = ["GET", "HEAD"]
    cached_methods         = ["GET", "HEAD"]
    cache_policy_id        = "658327ea-f89d-4fab-a63d-7e88639e58f6"
    compress               = true
  }

  # 4. /.well-known/*
  ordered_cache_behavior {
    path_pattern           = "/.well-known/*"
    target_origin_id       = "S3StaticOrigin"
    viewer_protocol_policy = "redirect-to-https"
    allowed_methods        = ["GET", "HEAD"]
    cached_methods         = ["GET", "HEAD"]
    cache_policy_id        = "658327ea-f89d-4fab-a63d-7e88639e58f6"
    compress               = true
  }

  # 5. /static/*
  ordered_cache_behavior {
    path_pattern           = "/static/*"
    target_origin_id       = "S3StaticOrigin"
    viewer_protocol_policy = "redirect-to-https"
    allowed_methods        = ["GET", "HEAD"]
    cached_methods         = ["GET", "HEAD"]
    cache_policy_id        = "658327ea-f89d-4fab-a63d-7e88639e58f6"
    compress               = true
  }

  # ----------------------------------------------------------------------------
  # Default Cache Behavior: 動的リクエスト
  # Managed-CachingDisabled: 4135ea2d-6df8-44a3-9df3-4b5a84be39ad
  # Managed-AllViewer: 216adef6-5c7f-47e4-b989-5492eafa07d3 (HTTPS 時は Host ヘッダー転送で ALB 証明書検証)
  # Managed-AllViewerExceptHostHeader: b689b0a8-53d0-40ab-baf2-68738e2966ac
  # ----------------------------------------------------------------------------
  default_cache_behavior {
    target_origin_id       = "DynamicAppOrigin"
    viewer_protocol_policy = "redirect-to-https"
    allowed_methods        = ["DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT"]
    cached_methods         = ["GET", "HEAD"]
    compress               = true

    cache_policy_id          = "4135ea2d-6df8-44a3-9df3-4b5a84be39ad" # CachingDisabled
    origin_request_policy_id = local.use_alb_https ? "216adef6-5c7f-47e4-b989-5492eafa07d3" : "b689b0a8-53d0-40ab-baf2-68738e2966ac"
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = !(var.enable_custom_domain && var.domain_name != "")
    acm_certificate_arn            = var.enable_custom_domain && var.domain_name != "" ? aws_acm_certificate.cert[0].arn : null
    ssl_support_method             = var.enable_custom_domain && var.domain_name != "" ? "sni-only" : null
    minimum_protocol_version       = var.enable_custom_domain && var.domain_name != "" ? "TLSv1.2_2021" : "TLSv1"
  }

  depends_on = [
    aws_lb_listener.https,
    aws_lb_listener_rule.forward_from_cloudfront_https
  ]

  tags = {
    Name = "${var.app_name}-cloudfront"
  }
}
