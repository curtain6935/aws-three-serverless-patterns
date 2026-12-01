# ==============================================================================
# AWS Certificate Manager (ACM) Public Certificate (us-east-1 for CloudFront)
# ==============================================================================

resource "aws_acm_certificate" "cert" {
  count             = var.domain_name != "" ? 1 : 0
  provider          = aws.us_east_1
  domain_name       = var.domain_name
  validation_method = "DNS"

  lifecycle {
    create_before_destroy = true
  }

  tags = {
    Name = "${var.app_name}-acm-cert"
  }
}

# 証明書の DNS 検証完了リソース (post-cname 時に検証完了を保証)
resource "aws_acm_certificate_validation" "cert" {
  count           = (var.enable_custom_domain && var.domain_name != "") ? 1 : 0
  provider        = aws.us_east_1
  certificate_arn = aws_acm_certificate.cert[0].arn

  timeouts {
    create = "45m"
  }
}

# ==============================================================================
# AWS Certificate Manager (ACM) Public Certificate (ALB Region for Origin HTTPS)
# us-east-1 以外のリージョンに ALB を配置する場合のみ、同一 domain_name で発行
# (us-east-1 の場合は上の aws_acm_certificate.cert を CloudFront と ALB で 1 通共有)
# ==============================================================================

resource "aws_acm_certificate" "alb" {
  count             = (var.domain_name != "" && var.aws_region != "us-east-1") ? 1 : 0
  domain_name       = var.domain_name
  validation_method = "DNS"

  lifecycle {
    create_before_destroy = true
  }

  tags = {
    Name = "${var.app_name}-alb-acm-cert"
  }
}

resource "aws_acm_certificate_validation" "alb" {
  count           = (var.enable_custom_domain && var.domain_name != "" && var.aws_region != "us-east-1") ? 1 : 0
  certificate_arn = aws_acm_certificate.alb[0].arn

  timeouts {
    create = "45m"
  }
}
