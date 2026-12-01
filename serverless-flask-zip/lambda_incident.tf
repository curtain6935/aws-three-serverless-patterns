# ==============================================================================
# Incident Handler Lambda (Emergency Slack Alerts & Incident Routing)
# ==============================================================================

data "archive_file" "incident_handler_zip" {
  type        = "zip"
  source_file = "${path.module}/lambda/incident_handler/incident_handler.py"
  output_path = "${path.module}/lambda_incident_handler.zip"
}

resource "aws_iam_role" "lambda_incident" {
  name = "${var.app_name}-lambda-incident-role"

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
    Name = "${var.app_name}-lambda-incident-role"
  }
}

resource "aws_iam_role_policy_attachment" "lambda_incident_basic" {
  role       = aws_iam_role.lambda_incident.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "lambda_incident_custom" {
  name = "${var.app_name}-lambda-incident-policy"
  role = aws_iam_role.lambda_incident.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "S3NotificationLogs"
        Effect = "Allow"
        Action = [
          "s3:PutObject"
        ]
        Resource = [
          "${aws_s3_bucket.reports.arn}/logs/*"
        ]
      }
    ]
  })
}

resource "aws_lambda_function" "incident_handler" {
  function_name = "${var.app_name}-incident-handler"
  role          = aws_iam_role.lambda_incident.arn
  handler       = "incident_handler.lambda_handler"
  runtime       = "python3.12"
  architectures = ["arm64"]
  timeout       = 30
  memory_size   = 256
  layers        = [aws_lambda_layer_version.common.arn]

  filename         = data.archive_file.incident_handler_zip.output_path
  source_code_hash = data.archive_file.incident_handler_zip.output_base64sha256

  environment {
    variables = {
      SLACK_WEBHOOK_URL        = var.slack_webhook_url
      SLACK_DEBUG_MODE         = tostring(var.slack_debug_mode)
      APP_NAME                 = var.app_name
      AUTO_REMEDIATION_ENABLED = "false"
      ECS_CLUSTER_NAME         = ""
      ECS_SERVICE_NAME         = ""
      S3_BUCKET_NAME           = aws_s3_bucket.reports.id
    }
  }

  tags = {
    Name = "${var.app_name}-incident-handler"
  }
}

resource "aws_cloudwatch_log_group" "incident_handler" {
  name              = "/aws/lambda/${aws_lambda_function.incident_handler.function_name}"
  retention_in_days = 30

  tags = {
    Name = "${var.app_name}-incident-handler-logs"
  }
}
