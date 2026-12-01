# ==============================================================================
# CloudWatch Alarms & EventBridge Rules for Incident Monitoring & Self-Healing
# ==============================================================================

# SNS トピック (アラート通知用)
resource "aws_sns_topic" "alerts" {
  name = "${var.app_name}-alerts"

  tags = {
    Name = "${var.app_name}-alerts"
  }
}

# ------------------------------------------------------------------------------
# 1. ECS CPU 暴走・高負荷アラーム (85% 以上 ➔ 自動自己治癒リサイクル)
# ------------------------------------------------------------------------------
resource "aws_cloudwatch_metric_alarm" "ecs_cpu_runaway" {
  alarm_name          = "${var.app_name}-ecs-cpu-runaway"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 2
  metric_name         = "CPUUtilization"
  namespace           = "AWS/ECS"
  period              = 60
  statistic           = "Average"
  threshold           = 85
  alarm_description   = "ECS CPU utilization exceeded 85% for 2 consecutive periods. Triggers auto-remediation restart."
  treat_missing_data  = "notBreaching"

  dimensions = {
    ClusterName = aws_ecs_cluster.main.name
    ServiceName = aws_ecs_service.app.name
  }

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]

  tags = {
    Name = "${var.app_name}-ecs-cpu-runaway-alarm"
  }
}

# ------------------------------------------------------------------------------
# 2. ALB 5xx エラー急増アラーム (1分間に 5 件以上)
# ------------------------------------------------------------------------------
resource "aws_cloudwatch_metric_alarm" "alb_5xx" {
  alarm_name          = "${var.app_name}-alb-5xx-high"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 1
  metric_name         = "HTTPCode_Target_5XX_Count"
  namespace           = "AWS/ApplicationELB"
  period              = 60
  statistic           = "Sum"
  threshold           = 5
  alarm_description   = "ALB target returned 5 or more 5XX errors within 1 minute. Critical web server failure."
  treat_missing_data  = "notBreaching"

  dimensions = {
    LoadBalancer = aws_lb.main.arn_suffix
  }

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]

  tags = {
    Name = "${var.app_name}-alb-5xx-alarm"
  }
}

# ------------------------------------------------------------------------------
# 3. ECS タスク OOMKilled (ExitCode 137) 検知 EventBridge ルール
# ------------------------------------------------------------------------------
resource "aws_cloudwatch_event_rule" "ecs_oom" {
  name        = "${var.app_name}-ecs-oom-rule"
  description = "Trigger Lambda when an ECS task is killed due to memory limit (ExitCode: 137)"

  event_pattern = jsonencode({
    source      = ["aws.ecs"]
    detail-type = ["ECS Task State Change"]
    detail = {
      clusterArn = [aws_ecs_cluster.main.arn]
      lastStatus = ["STOPPED"]
      stopCode   = ["EssentialContainerExited"]
      containers = {
        exitCode = [137]
      }
    }
  })

  tags = {
    Name = "${var.app_name}-ecs-oom-rule"
  }
}

# ------------------------------------------------------------------------------
# 4. ECS デプロイ完了検知 EventBridge ルール
# ------------------------------------------------------------------------------
resource "aws_cloudwatch_event_rule" "ecs_deployment" {
  name        = "${var.app_name}-ecs-deployment-rule"
  description = "Capture ECS Service Deployment Completed events"

  event_pattern = jsonencode({
    source      = ["aws.ecs"]
    detail-type = ["ECS Deployment State Change"]
    detail = {
      eventName = ["SERVICE_DEPLOYMENT_COMPLETED"]
    }
  })

  tags = {
    Name = "${var.app_name}-ecs-deployment-rule"
  }
}
