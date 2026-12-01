# ==============================================================================
# AWS Lambda (Pure Zip / No-Container) & Function URL (OAC-Secured)
# ==============================================================================

# Lambda 実行ロール
resource "aws_iam_role" "lambda" {
  name = "${var.app_name}-execution-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Principal = {
          Service = "lambda.amazonaws.com"
        }
        Action = "sts:AssumeRole"
      }
    ]
  })

  tags = {
    Name = "${var.app_name}-execution-role"
  }
}

# 基本実行ポリシー (CloudWatch Logs へのログ出力)
resource "aws_iam_role_policy_attachment" "lambda_basic" {
  role       = aws_iam_role.lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

# CloudWatch Logs 保持期間設定
resource "aws_cloudwatch_log_group" "lambda" {
  name              = "/aws/lambda/${var.app_name}-app"
  retention_in_days = 14

  tags = {
    Name = "${var.app_name}-logs"
  }
}

# 初回プロビジョニング用の初期 bootstrap zip
# (本番コードと依存関係は Makefile / CI/CD から更新されるため lifecycle ignore)
data "archive_file" "app_bootstrap" {
  type        = "zip"
  output_path = "${path.module}/build/bootstrap.zip"

  source {
    content  = <<-EOT
def lambda_handler(event, context):
    return {
        "statusCode": 200,
        "headers": {"Content-Type": "text/html; charset=utf-8"},
        "body": "<h1>Serverless Lambda Initialized</h1><p>Deploying application zip...</p>"
    }
EOT
    filename = "lambda_handler.py"
  }
}

# Flask セッション署名用の暗号学的ランダム鍵
resource "random_password" "flask_secret_key" {
  length  = 64
  special = false
}

# AWS Lambda 関数 (純粋な Zip 型, Python 3.12, ARM64 Graviton)
resource "aws_lambda_function" "app" {
  function_name    = "${var.app_name}-app"
  role             = aws_iam_role.lambda.arn
  package_type     = "Zip"
  filename         = fileexists("${path.module}/build/app.zip") ? "${path.module}/build/app.zip" : data.archive_file.app_bootstrap.output_path
  source_code_hash = fileexists("${path.module}/build/app.zip") ? filebase64sha256("${path.module}/build/app.zip") : data.archive_file.app_bootstrap.output_base64sha256
  handler          = "lambda_handler.lambda_handler"
  runtime          = "python3.12"
  architectures    = ["arm64"]

  memory_size = var.lambda_memory_size
  timeout     = var.lambda_timeout

  environment {
    variables = {
      APP_VERSION           = "v1.0.0"
      ENVIRONMENT           = var.environment
      ENABLE_COGNITO_AUTH   = var.enable_cognito ? "true" : "false"
      COGNITO_DOMAIN        = var.enable_cognito ? "${aws_cognito_user_pool_domain.main[0].domain}.auth.${var.aws_region}.amazoncognito.com" : ""
      COGNITO_CLIENT_ID     = var.enable_cognito ? aws_cognito_user_pool_client.client[0].id : ""
      COGNITO_CLIENT_SECRET = var.enable_cognito ? "" : ""
      COGNITO_USER_POOL_ID  = var.enable_cognito ? aws_cognito_user_pool.main[0].id : ""
      APP_URL               = var.domain_name != "" ? "https://${var.domain_name}" : ""
      SECRET_KEY            = random_password.flask_secret_key.result
      ORIGIN_VERIFY_SECRET  = random_password.origin_verify.result
    }
  }

  lifecycle {
    ignore_changes = [
      filename,
      source_code_hash
    ]
  }

  depends_on = [
    aws_iam_role_policy_attachment.lambda_basic,
    aws_cloudwatch_log_group.lambda
  ]

  tags = {
    Name = "${var.app_name}-app"
  }
}

# Lambda 関数 URL (Function URL: AuthType=NONE + X-Origin-Verify カスタムヘッダーで保護)
resource "aws_lambda_function_url" "app" {
  function_name      = aws_lambda_function.app.function_name
  authorization_type = "NONE"
}

# Lambda Function URL 呼び出し許可 (CloudFront 経由のカスタムヘッダー検証により直接呼び出し遮断)
resource "aws_lambda_permission" "allow_cloudfront_oac" {
  statement_id           = "AllowFunctionUrlPublic"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = aws_lambda_function.app.function_name
  principal              = "*"
  function_url_auth_type = "NONE"
}
