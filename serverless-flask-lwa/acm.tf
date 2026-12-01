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
