# ==============================================================================
# Canary Prober Lambda (Hourly Synthetic Monitoring for /healthz & Cognito Login)
# ==============================================================================

data "archive_file" "canary_prober_zip" {
  type        = "zip"
  source_file = "${path.module}/lambda/canary_prober/canary_prober.py"
  output_path = "${path.module}/lambda_canary_prober.zip"
}

resource "aws_iam_role" "lambda_canary" {
  name = "${var.app_name}-lambda-canary-role"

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
    Name = "${var.app_name}-lambda-canary-role"
  }
}

resource "aws_iam_role_policy_attachment" "lambda_canary_basic" {
  role       = aws_iam_role.lambda_canary.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "lambda_canary_s3" {
  name = "${var.app_name}-lambda-canary-s3-policy"
  role = aws_iam_role.lambda_canary.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "S3CanaryStateAccess"
        Effect = "Allow"
        Action = [
          "s3:GetObject",
          "s3:PutObject"
        ]
        Resource = "${aws_s3_bucket.reports.arn}/*"
      }
    ]
  })
}

resource "aws_lambda_function" "canary_prober" {
  function_name = "${var.app_name}-canary-prober"
  role          = aws_iam_role.lambda_canary.arn
  handler       = "canary_prober.lambda_handler"
  runtime       = "python3.12"
  architectures = ["arm64"]
  timeout       = 30
  memory_size   = 256
  layers        = [aws_lambda_layer_version.common.arn]

  filename         = data.archive_file.canary_prober_zip.output_path
  source_code_hash = data.archive_file.canary_prober_zip.output_base64sha256

  environment {
    variables = {
      APP_NAME          = var.app_name
      SLACK_WEBHOOK_URL = var.slack_webhook_url
      SLACK_DEBUG_MODE  = tostring(var.slack_debug_mode)
      CLOUDFRONT_DOMAIN = aws_cloudfront_distribution.main.domain_name
      CUSTOM_DOMAIN     = var.domain_name
      S3_BUCKET_NAME    = aws_s3_bucket.reports.id
    }
  }

  tags = {
    Name = "${var.app_name}-canary-prober"
  }
}

resource "aws_cloudwatch_log_group" "canary_prober" {
  name              = "/aws/lambda/${aws_lambda_function.canary_prober.function_name}"
  retention_in_days = 30

  tags = {
    Name = "${var.app_name}-canary-prober-logs"
  }
}

# ------------------------------------------------------------------------------
# EventBridge Schedule: 1時間ごと (毎時 0 分) に自動実行
# ------------------------------------------------------------------------------
resource "aws_cloudwatch_event_rule" "canary_hourly" {
  name                = "${var.app_name}-canary-hourly-rule"
  description         = "Trigger hourly synthetic canary check for /healthz and Cognito login"
  schedule_expression = "cron(0 * * * ? *)"

  tags = {
    Name = "${var.app_name}-canary-hourly-rule"
  }
}

resource "aws_cloudwatch_event_target" "canary_hourly_target" {
  rule      = aws_cloudwatch_event_rule.canary_hourly.name
  target_id = "CanaryProberHourly"
  arn       = aws_lambda_function.canary_prober.arn
}

resource "aws_lambda_permission" "allow_eventbridge_canary" {
  statement_id  = "AllowEventBridgeCanaryHourly"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.canary_prober.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.canary_hourly.arn
}
