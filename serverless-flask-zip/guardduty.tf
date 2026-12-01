# ==============================================================================
# AWS GuardDuty Integration (EventBridge ➔ Incident Handler ➔ Slack)
# ==============================================================================

variable "enable_guardduty" {
  description = "GuardDuty 脅威検知を有効化するかどうか"
  type        = bool
  default     = true
}

resource "aws_guardduty_detector" "main" {
  count                        = var.enable_guardduty ? 1 : 0
  enable                       = true
  finding_publishing_frequency = "FIFTEEN_MINUTES"

  tags = {
    Name = "${var.app_name}-guardduty"
  }
}

# EventBridge ルール: 深刻度 Medium 以上 (Severity >= 4.0) の Finding を検知
resource "aws_cloudwatch_event_rule" "guardduty_findings" {
  name        = "${var.app_name}-guardduty-findings-rule"
  description = "Capture GuardDuty findings with severity >= 4.0 and route to incident handler"

  event_pattern = jsonencode({
    source      = ["aws.guardduty"]
    detail-type = ["GuardDuty Finding"]
    detail = {
      severity = [
        { numeric = [">=", 4.0] }
      ]
    }
  })

  tags = {
    Name = "${var.app_name}-guardduty-findings-rule"
  }
}

resource "aws_cloudwatch_event_target" "guardduty_to_incident" {
  rule      = aws_cloudwatch_event_rule.guardduty_findings.name
  target_id = "GuardDutyToIncidentHandler"
  arn       = aws_lambda_function.incident_handler.arn
}

resource "aws_lambda_permission" "allow_eventbridge_guardduty" {
  statement_id  = "AllowEventBridgeGuardDuty"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.incident_handler.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.guardduty_findings.arn
}
