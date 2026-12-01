# ==============================================================================
# Weekly Reporter Lambda (Traffic Stats, WAF Stats, Cost & Cognito to Slack)
# ==============================================================================

data "archive_file" "weekly_reporter_zip" {
  type        = "zip"
  source_file = "${path.module}/lambda/weekly_reporter/weekly_reporter.py"
  output_path = "${path.module}/lambda_weekly_reporter.zip"
}

resource "aws_iam_role" "lambda_weekly" {
  name = "${var.app_name}-lambda-weekly-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Action = "sts:AssumeRole"
        Effect = "Allow"
        Principal = {
          Service = "lambda.amazonaws.com"
        }
      }
    ]
  })

  tags = {
    Name = "${var.app_name}-lambda-weekly-role"
  }
}

resource "aws_iam_role_policy_attachment" "lambda_weekly_basic" {
  role       = aws_iam_role.lambda_weekly.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "lambda_weekly_custom" {
  name = "${var.app_name}-lambda-weekly-policy"
  role = aws_iam_role.lambda_weekly.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "S3Access"
        Effect = "Allow"
        Action = [
          "s3:GetObject",
          "s3:PutObject",
          "s3:ListBucket"
        ]
        Resource = [
          aws_s3_bucket.reports.arn,
          "${aws_s3_bucket.reports.arn}/*"
        ]
      },
      {
        Sid    = "CloudWatchMetricsAccess"
        Effect = "Allow"
        Action = [
          "cloudwatch:GetMetricData",
          "cloudwatch:GetMetricStatistics",
          "cloudwatch:ListMetrics",
          "cloudwatch:DescribeAlarmHistory"
        ]
        Resource = "*"
      },
      {
        Sid    = "CostExplorerAccess"
        Effect = "Allow"
        Action = [
          "ce:GetCostAndUsage"
        ]
        Resource = "*"
      },
      {
        Sid    = "CognitoReadOnlyAccess"
        Effect = "Allow"
        Action = [
          "cognito-idp:ListUsers",
          "cognito-idp:DescribeUserPool"
        ]
        Resource = "*"
      },
      {
        Sid    = "CloudWatchLogsAccess"
        Effect = "Allow"
        Action = [
          "logs:FilterLogEvents",
          "logs:DescribeLogStreams",
          "logs:DescribeLogGroups"
        ]
        Resource = "*"
      }
    ]
  })
}

resource "aws_lambda_function" "weekly_reporter" {
  function_name = "${var.app_name}-weekly-reporter"
  role          = aws_iam_role.lambda_weekly.arn
  handler       = "weekly_reporter.lambda_handler"
  runtime       = "python3.12"
  architectures = ["arm64"]
  timeout       = 45
  memory_size   = 256
  layers        = [aws_lambda_layer_version.common.arn]

  filename         = data.archive_file.weekly_reporter_zip.output_path
  source_code_hash = data.archive_file.weekly_reporter_zip.output_base64sha256

  environment {
    variables = {
      SLACK_WEBHOOK_URL       = var.slack_webhook_url
      SLACK_DEBUG_MODE        = tostring(var.slack_debug_mode)
      APP_NAME                = var.app_name
      S3_BUCKET_NAME          = aws_s3_bucket.reports.id
      COGNITO_USER_POOL_ID    = var.enable_cognito ? aws_cognito_user_pool.main[0].id : ""
      WAF_NAME                = aws_wafv2_web_acl.main.name
      USD_JPY_RATE            = tostring(var.usd_jpy_rate)
      CLOUDFRONT_DIST_ID      = aws_cloudfront_distribution.main.id
      ALB_ARN_SUFFIX          = aws_lb.main.arn_suffix
      TARGET_GROUP_ARN_SUFFIX = aws_lb_target_group.app.arn_suffix
      GLOBAL_AWS_REGION       = var.aws_region
    }
  }

  tags = {
    Name = "${var.app_name}-weekly-reporter"
  }
}

resource "aws_cloudwatch_log_group" "weekly_reporter" {
  name              = "/aws/lambda/${aws_lambda_function.weekly_reporter.function_name}"
  retention_in_days = 30

  tags = {
    Name = "${var.app_name}-weekly-reporter-logs"
  }
}

# ------------------------------------------------------------------------------
# EventBridge Schedule: 毎週月曜 09:00 JST (00:00 UTC) にサマリー投稿
# ------------------------------------------------------------------------------
resource "aws_cloudwatch_event_rule" "weekly_summary" {
  name                = "${var.app_name}-weekly-summary-rule"
  description         = "Trigger weekly operational summary report for Slack"
  schedule_expression = "cron(0 0 ? * MON *)" # 毎週月曜 00:00 UTC = 09:00 JST

  tags = {
    Name = "${var.app_name}-weekly-summary-rule"
  }
}

resource "aws_cloudwatch_event_target" "weekly_summary_target" {
  rule      = aws_cloudwatch_event_rule.weekly_summary.name
  target_id = "WeeklyReporterSlack"
  arn       = aws_lambda_function.weekly_reporter.arn
  input     = jsonencode({ action = "weekly_summary" })
}

resource "aws_lambda_permission" "allow_eventbridge_weekly" {
  statement_id  = "AllowEventBridgeWeekly"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.weekly_reporter.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.weekly_summary.arn
}
