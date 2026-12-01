# ==============================================================================
# AWS Security Hub Integration (EventBridge ➔ Incident Handler ➔ Slack)
# ==============================================================================

# EventBridge ルール: Security Hub の CRITICAL / HIGH / MEDIUM インシデント検知
resource "aws_cloudwatch_event_rule" "security_hub_findings" {
  name        = "${var.app_name}-sechub-findings-rule"
  description = "Capture Security Hub CRITICAL, HIGH, and MEDIUM findings and route to incident handler"

  event_pattern = jsonencode({
    source      = ["aws.securityhub"]
    detail-type = ["Security Hub Findings - Imported"]
    detail = {
      findings = {
        Severity = {
          Label = ["CRITICAL", "HIGH", "MEDIUM"]
        }
        RecordState = ["ACTIVE"]
      }
    }
  })

  tags = {
    Name = "${var.app_name}-sechub-findings-rule"
  }
}

resource "aws_cloudwatch_event_target" "security_hub_to_incident" {
  rule      = aws_cloudwatch_event_rule.security_hub_findings.name
  target_id = "SecurityHubToIncidentHandler"
  arn       = aws_lambda_function.incident_handler.arn
}

resource "aws_lambda_permission" "allow_eventbridge_security_hub" {
  statement_id  = "AllowEventBridgeSecurityHub"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.incident_handler.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.security_hub_findings.arn
}
