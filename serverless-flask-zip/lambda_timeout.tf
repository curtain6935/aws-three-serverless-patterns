# ==============================================================================
# Lambda Execution Timeout Monitoring & Real-time Slack Alert
# ==============================================================================
# CloudWatch Logs サブスクリプションフィルターにより、関数のタイムアウト強制終了
# ("Task timed out after XX.XX seconds") を検知して即座に incident_handler 経由で Slack 発報

resource "aws_cloudwatch_log_subscription_filter" "lambda_timeout" {
  name            = "${var.app_name}-timeout-subscription-filter"
  log_group_name  = aws_cloudwatch_log_group.lambda.name
  filter_pattern  = "?\"Task timed out after\" ?\"timed out\""
  destination_arn = aws_lambda_function.incident_handler.arn
}

resource "aws_lambda_permission" "allow_cloudwatch_logs_timeout" {
  statement_id  = "AllowExecutionFromCloudWatchLogsTimeout"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.incident_handler.function_name
  principal     = "logs.amazonaws.com"
  source_arn    = "${aws_cloudwatch_log_group.lambda.arn}:*"
}
