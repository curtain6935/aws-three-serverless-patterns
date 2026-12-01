# ==============================================================================
# AWS WAFv2 Web ACL (CloudFront Scope / us-east-1)
# ==============================================================================

resource "aws_wafv2_web_acl" "main" {
  provider = aws.us_east_1
  name     = "${var.app_name}-waf"
  scope    = "CLOUDFRONT"

  default_action {
    allow {}
  }

  # ルール 1: AWS マネージド コアルールセット (CRS)
  rule {
    name     = "AWSManagedRulesCommonRuleSet"
    priority = 10

    override_action {
      none {}
    }

    statement {
      managed_rule_group_statement {
        name        = "AWSManagedRulesCommonRuleSet"
        vendor_name = "AWS"
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${var.app_name}-waf-crs"
      sampled_requests_enabled   = true
    }
  }

  # ルール 2: 既知の悪意ある入力防御 (KnownBadInputs)
  rule {
    name     = "AWSManagedRulesKnownBadInputsRuleSet"
    priority = 20

    override_action {
      none {}
    }

    statement {
      managed_rule_group_statement {
        name        = "AWSManagedRulesKnownBadInputsRuleSet"
        vendor_name = "AWS"
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${var.app_name}-waf-bad-inputs"
      sampled_requests_enabled   = true
    }
  }

  # ルール 3: SQL インジェクション防御 (SQLi)
  rule {
    name     = "AWSManagedRulesSQLiRuleSet"
    priority = 30

    override_action {
      none {}
    }

    statement {
      managed_rule_group_statement {
        name        = "AWSManagedRulesSQLiRuleSet"
        vendor_name = "AWS"
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${var.app_name}-waf-sqli"
      sampled_requests_enabled   = true
    }
  }

  # ルール 4: 脆弱性スキャン・機密ファイルアクセス即時遮断 (BlockSensitivePaths)
  rule {
    name     = "BlockSensitivePaths"
    priority = 40

    action {
      block {}
    }

    statement {
      byte_match_statement {
        field_to_match {
          uri_path {}
        }
        positional_constraint = "CONTAINS"
        search_string         = ".env"
        text_transformation {
          priority = 0
          type     = "LOWERCASE"
        }
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${var.app_name}-waf-block-env"
      sampled_requests_enabled   = true
    }
  }

  visibility_config {
    cloudwatch_metrics_enabled = true
    metric_name                = "${var.app_name}-waf"
    sampled_requests_enabled   = true
  }

  tags = {
    Name = "${var.app_name}-waf"
  }
}
