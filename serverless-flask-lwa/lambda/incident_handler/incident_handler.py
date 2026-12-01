import base64
import gzip
import json
import logging
import os
import re
import urllib.parse
from datetime import datetime, timezone, timedelta
import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)

SLACK_WEBHOOK_URL = os.environ.get("SLACK_WEBHOOK_URL", "").strip()
APP_NAME = os.environ.get("APP_NAME", "flask-app")
AWS_REGION = os.environ.get("AWS_REGION", os.environ.get("AWS_DEFAULT_REGION", "us-east-1")).strip()
AUTO_REMEDIATION_ENABLED = os.environ.get("AUTO_REMEDIATION_ENABLED", "true").lower() == "true"
ECS_CLUSTER_NAME = os.environ.get("ECS_CLUSTER_NAME", "")
ECS_SERVICE_NAME = os.environ.get("ECS_SERVICE_NAME", "")

# Common utilities from Lambda Layer
from slack_notifier import JST, format_jst_time, send_slack_notification


def send_slack_message(blocks, fallback_text):
    return send_slack_notification(blocks, fallback_text, category="incident")


def handle_cloudwatch_alarm(record):
    """SNS 経由の CloudWatch アラーム (CPU 暴走、ALB 5xx 急増等)"""
    sns_subject = record.get("Sns", {}).get("Subject", "")
    sns_raw_msg = record.get("Sns", {}).get("Message", "")

    try:
        sns_msg = json.loads(sns_raw_msg)
    except Exception:
        sns_msg = {"AlarmName": sns_subject, "NewStateValue": "ALARM", "NewStateReason": sns_raw_msg}

    alarm_name = sns_msg.get("AlarmName", "UnknownAlarm")
    new_state = sns_msg.get("NewStateValue", "UNKNOWN")
    reason = sns_msg.get("NewStateReason", "No reason provided")
    timestamp = format_jst_time(sns_msg.get("StateChangeTime", datetime.now(timezone.utc).isoformat()))
    metric_name = sns_msg.get("Trigger", {}).get("MetricName", "CustomMetric")
    namespace = sns_msg.get("Trigger", {}).get("Namespace", "")

    console_url = f"https://{AWS_REGION}.console.aws.amazon.com/cloudwatch/home?region={AWS_REGION}#alarmsV2:alarm/{urllib.parse.quote(alarm_name)}"

    if new_state == "ALARM":
        color_emoji = "🔴"
        title_prefix = "[ALARM: 異常検知]"
    elif new_state == "OK":
        color_emoji = "🟢"
        title_prefix = "[OK: 正常復旧]"
    else:
        color_emoji = "⚪"
        title_prefix = f"[{new_state}]"

    btn_element = {
        "type": "button",
        "text": {"type": "plain_text", "text": "AWS コンソールで確認"},
        "url": console_url,
    }
    if new_state == "ALARM":
        btn_element["style"] = "primary"

    blocks = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"{color_emoji} {title_prefix} {alarm_name}"[:150],
                "emoji": True,
            },
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*環境:* `{APP_NAME}`"},
                {"type": "mrkdwn", "text": f"*状態:* `{new_state}`"},
                {"type": "mrkdwn", "text": f"*発生日時:* {timestamp}"},
                {"type": "mrkdwn", "text": f"*対象メトリクス:* `{namespace}/{metric_name}`"},
            ],
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*詳細理由:*\n```{reason}```",
            },
        },
        {
            "type": "actions",
            "elements": [btn_element],
        },
    ]

    fallback = f"[{new_state}] {alarm_name}: {reason}"
    send_slack_message(blocks, fallback)

    # 自己治癒: 持続的 CPU 暴走時の自動タスクローテーション
    if new_state == "ALARM" and "cpu-runaway" in alarm_name and AUTO_REMEDIATION_ENABLED and ECS_CLUSTER_NAME and ECS_SERVICE_NAME:
        execute_auto_remediation_ecs_restart("持続的 CPU 高負荷検知")


def execute_auto_remediation_ecs_restart(reason_text):
    """自己治癒: サービスを強制再デプロイしてタスクを新品へローテーション"""
    ecs = boto3.client("ecs", region_name=AWS_REGION)
    try:
        logger.info(f"Triggering auto-remediation restart for {ECS_CLUSTER_NAME}/{ECS_SERVICE_NAME}...")
        ecs.update_service(
            cluster=ECS_CLUSTER_NAME,
            service=ECS_SERVICE_NAME,
            forceNewDeployment=True,
        )
        report_blocks = [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"🟡 *【自己治癒発動】*: `{reason_text}`\n"
                        f"ECS サービス `{ECS_SERVICE_NAME}` の強制再デプロイを開始しました。\n"
                        f"無停止で新しいタスクへローテーションされます。"
                    ),
                },
            }
        ]
        send_slack_message(report_blocks, f"[自己治癒発動] {ECS_SERVICE_NAME} 再起動開始")
    except Exception as e:
        logger.error(f"Auto-remediation failed: {e}")
        fail_blocks = [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"🚨 *[要人間対応]*: 自己治癒スクリプトの実行に失敗しました:\n```{e}```",
                },
            }
        ]
        send_slack_message(fail_blocks, f"[自己治癒失敗] {e}")


def handle_eventbridge_oom(event):
    """ECS タスク OOMKilled (ExitCode 137) 検知"""
    detail = event.get("detail", {})
    task_arn = detail.get("taskArn", "UnknownTask")
    task_id = task_arn.split("/")[-1]
    cluster_arn = detail.get("clusterArn", "")
    cluster_name = cluster_arn.split("/")[-1] or ECS_CLUSTER_NAME
    stopped_reason = detail.get("stoppedReason", "OutOfMemoryError: Container killed due to memory usage")
    containers = detail.get("containers", [])
    container_names = [c.get("name", "app") for c in containers if c.get("exitCode") == 137]
    timestamp = format_jst_time(event.get("time", datetime.now(timezone.utc).isoformat()))

    console_url = f"https://{AWS_REGION}.console.aws.amazon.com/ecs/v2/clusters/{cluster_name}/tasks/{task_id}?region={AWS_REGION}"

    blocks = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": "🚨 【OOMKilled】 ECS コンテナ強制終了を検知",
                "emoji": True,
            },
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*環境:* `{APP_NAME}`"},
                {"type": "mrkdwn", "text": f"*クラスタ:* `{cluster_name}`"},
                {"type": "mrkdwn", "text": f"*タスク ID:* `{task_id}`"},
                {"type": "mrkdwn", "text": f"*停止コンテナ:* `{', '.join(container_names) or 'app'}` (ExitCode: 137)"},
                {"type": "mrkdwn", "text": f"*発生日時:* {timestamp}"},
            ],
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*停止理由:*\n```{stopped_reason}```\n💡 *ECS サービスコントローラーが健全な代替タスクを自動起動（自己治癒）しています。*",
            },
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "ECS タスク詳細を確認"},
                    "url": console_url,
                    "style": "danger",
                }
            ],
        },
    ]

    fallback = f"🚨 [OOMKilled] ECS Task {task_id} killed due to memory limit"
    send_slack_message(blocks, fallback)


def handle_lambda_timeout(log_group, log_message, timestamp_ms=None):
    """CloudWatch Logs サブスクリプションフィルター経由の Lambda タイムアウト検知"""
    dt_str = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S JST")
    if timestamp_ms:
        dt_str = datetime.fromtimestamp(timestamp_ms / 1000.0, tz=JST).strftime("%Y-%m-%d %H:%M:%S JST")

    # 例: "Task timed out after 30.00 seconds" または "Task timed out after 3.00 seconds"
    timeout_sec_match = re.search(r"timed out after ([\d\.]+) seconds", log_message, re.IGNORECASE)
    timeout_sec = timeout_sec_match.group(1) if timeout_sec_match else "N/A"

    function_name = log_group.replace("/aws/lambda/", "") if log_group else APP_NAME
    console_url = f"https://{AWS_REGION}.console.aws.amazon.com/lambda/home?region={AWS_REGION}#/functions/{function_name}?tab=monitoring"

    blocks = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": "⏱️ 【Lambda タイムアウト検知】 制限時間を超過しました",
                "emoji": True,
            },
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*環境:* `{APP_NAME}`"},
                {"type": "mrkdwn", "text": f"*対象関数:* `{function_name}`"},
                {"type": "mrkdwn", "text": f"*制限設定:* *`{timeout_sec} 秒`*"},
                {"type": "mrkdwn", "text": f"*発生日時:* {dt_str}"},
            ],
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*ログ抜粋:*\n```{log_message.strip()}```\n"
                    f"💡 *リクエストが関数のタイムアウト設定上限（{timeout_sec}秒）に達して強制終了されました。処理の軽量化または Lambda のタイムアウト秒数延長を検討してください。*"
                ),
            },
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Lambda モニタリングを確認"},
                    "url": console_url,
                    "style": "primary",
                }
            ],
        },
    ]

    fallback = f"⏱️ [Lambda タイムアウト] {function_name} exceeded timeout limit ({timeout_sec}s)"
    send_slack_message(blocks, fallback)


def handle_guardduty_finding(event):
    """GuardDuty 脅威検知 (EventBridge)"""
    detail = event.get("detail", {})
    title = detail.get("title", "GuardDuty 脅威検知")
    finding_type = detail.get("type", "UnknownType")
    severity = float(detail.get("severity", 0.0))
    description = detail.get("description", "No description")
    resource_type = detail.get("resource", {}).get("resourceType", "Unknown")
    time_str = format_jst_time(detail.get("updatedAt", detail.get("createdAt", "")))

    severity_label = "CRITICAL" if severity >= 8.5 else "HIGH" if severity >= 7.0 else "MEDIUM" if severity >= 4.0 else "LOW"
    emoji = "🚨" if severity >= 7.0 else "⚠️"

    blocks = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": f"{emoji} 【GuardDuty 脅威検知: {severity_label}】 {title}"[:150], "emoji": True},
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*環境*: `{APP_NAME}`"},
                {"type": "mrkdwn", "text": f"*深刻度*: `{severity} ({severity_label})`"},
                {"type": "mrkdwn", "text": f"*脅威タイプ*: `{finding_type}`"},
                {"type": "mrkdwn", "text": f"*対象リソース*: `{resource_type}`"},
                {"type": "mrkdwn", "text": f"*発生日時*: {time_str}"},
                {"type": "mrkdwn", "text": f"*リージョン*: `{AWS_REGION}`"},
            ],
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*詳細内容*:\n```{description}```"},
        },
    ]
    send_slack_message(blocks, f"{emoji} 【GuardDuty 脅威検知: {severity_label}】 {title}")


def handle_security_hub_finding(event):
    """Security Hub 重大逸脱検知 (EventBridge)"""
    findings = event.get("detail", {}).get("findings", [])
    for f in findings:
        title = f.get("Title", "Security Hub 逸脱検知")
        desc = f.get("Description", "")
        sev_label = f.get("Severity", {}).get("Label", "HIGH")
        product = f.get("ProductName", "Security Hub")
        res_list = [r.get("Id", "") for r in f.get("Resources", [])]
        time_str = format_jst_time(f.get("UpdatedAt", f.get("CreatedAt", "")))

        emoji = "🚨" if sev_label == "CRITICAL" else "⚠️"
        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": f"{emoji} 【Security Hub 重大逸脱: {sev_label}】 {title}"[:150], "emoji": True},
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*環境*: `{APP_NAME}`"},
                    {"type": "mrkdwn", "text": f"*深刻度*: `{sev_label}`"},
                    {"type": "mrkdwn", "text": f"*製品/規格*: `{product}`"},
                    {"type": "mrkdwn", "text": f"*検知日時*: {time_str}"},
                    {"type": "mrkdwn", "text": f"*対象リソース*:\n`{', '.join(res_list)[:120]}`"},
                ],
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*詳細理由・推奨アクション*:\n```{desc}```"},
            },
        ]
        send_slack_message(blocks, f"{emoji} 【Security Hub 重大逸脱: {sev_label}】 {title}")


def handle_ecs_deployment(event):
    """ECS ローリングデプロイ完了検知 (EventBridge)"""
    detail = event.get("detail", {})
    resources = event.get("resources", [])
    service_arn = resources[0] if resources else detail.get("deploymentId", "")
    service_name = service_arn.split("/")[-1] if "/" in service_arn else (ECS_SERVICE_NAME or APP_NAME)
    cluster_name = service_arn.split("/")[-2] if len(service_arn.split("/")) >= 3 else (ECS_CLUSTER_NAME or APP_NAME)

    timestamp = format_jst_time(event.get("time", datetime.now(timezone.utc).isoformat()))
    reason = detail.get("reason", "ECS サービスのローリングアップデートが正常に完了しました。")

    console_url = f"https://{AWS_REGION}.console.aws.amazon.com/ecs/v2/clusters/{cluster_name}/services/{service_name}?region={AWS_REGION}"

    blocks = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": "🚀 【ECS デプロイ完了】新バージョンが正常反映されました",
                "emoji": True,
            },
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*環境:* `{APP_NAME}`"},
                {"type": "mrkdwn", "text": f"*サービス:* `{service_name}`"},
                {"type": "mrkdwn", "text": f"*クラスタ:* `{cluster_name}`"},
                {"type": "mrkdwn", "text": f"*ステータス:* `✅ COMPLETED`"},
                {"type": "mrkdwn", "text": f"*完了日時:* {timestamp}"},
            ],
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*詳細:* {reason}\n💡 *CI/CD パイプラインからビルドされた新コンテナタスクが無停止（ゼロダウンタイム）で本番稼働を開始しました。*",
            },
        },
    ]

    fallback = f"🚀 [ECS デプロイ完了] {service_name} の新バージョンが無停止で反映されました"
    send_slack_message(blocks, fallback)


def lambda_handler(event, context):
    logger.info("Received event: " + json.dumps(event))

    # パターン 1: CloudWatch Logs サブスクリプションフィルター (Lambda タイムアウト検知)
    if "awslogs" in event:
        try:
            compressed = base64.b64decode(event["awslogs"]["data"])
            decompressed = gzip.decompress(compressed)
            log_data = json.loads(decompressed.decode("utf-8"))
            log_group = log_data.get("logGroup", "")
            for le in log_data.get("logEvents", []):
                msg = le.get("message", "")
                if "timed out" in msg.lower():
                    handle_lambda_timeout(log_group, msg, le.get("timestamp"))
        except Exception as e:
            logger.error(f"Failed to process awslogs payload: {e}")

    # パターン 2: SNS からの呼び出し (CloudWatch Alarms)
    elif "Records" in event:
        for record in event["Records"]:
            if record.get("EventSource") == "aws:sns":
                handle_cloudwatch_alarm(record)

    # パターン 3: EventBridge からの呼び出し (ECS イベント: デプロイ完了 or OOMKilled)
    elif event.get("source") == "aws.ecs":
        detail_type = event.get("detail-type", "")
        if detail_type == "ECS Deployment State Change":
            handle_ecs_deployment(event)
        else:
            handle_eventbridge_oom(event)

    # パターン 4: EventBridge からの呼び出し (AWS GuardDuty Finding)
    elif event.get("source") == "aws.guardduty":
        handle_guardduty_finding(event)

    # パターン 5: EventBridge からの呼び出し (AWS Security Hub Finding)
    elif event.get("source") == "aws.securityhub":
        handle_security_hub_finding(event)

    # パターン 6: ダイレクトテスト呼び出し
    elif event.get("test") is True or event.get("action") == "manual_test":
        test_type = event.get("type", "general")
        if test_type == "oom":
            handle_eventbridge_oom({
                "source": "aws.ecs",
                "detail-type": "ECS Task State Change",
                "time": datetime.now(timezone.utc).isoformat(),
                "detail": {
                    "clusterArn": f"arn:aws:ecs:{AWS_REGION}:123456789012:cluster/{ECS_CLUSTER_NAME or APP_NAME}",
                    "taskArn": f"arn:aws:ecs:{AWS_REGION}:123456789012:task/{ECS_CLUSTER_NAME or APP_NAME}/demo-task-123",
                    "stoppedReason": "OutOfMemoryError: Container killed due to memory usage (ExitCode: 137)",
                    "containers": [{"name": "app", "exitCode": 137}]
                }
            })
        elif test_type == "timeout":
            handle_lambda_timeout(f"/aws/lambda/{APP_NAME}-app", "Task timed out after 30.00 seconds", int(datetime.now().timestamp() * 1000))
        elif test_type == "guardduty":
            handle_guardduty_finding({
                "source": "aws.guardduty",
                "detail-type": "GuardDuty Finding",
                "detail": {
                    "title": "UnauthorizedAccess:EC2/SSHBruteForce",
                    "type": "UnauthorizedAccess:EC2/SSHBruteForce",
                    "severity": 7.5,
                    "description": "EC2 instance is being subjected to an SSH brute force attack from malicious IP.",
                    "resource": {"resourceType": "Instance"},
                    "createdAt": datetime.now(timezone.utc).isoformat()
                }
            })
        elif test_type == "securityhub":
            handle_security_hub_finding({
                "source": "aws.securityhub",
                "detail-type": "Security Hub Findings - Imported",
                "detail": {
                    "findings": [{
                        "Title": "S3.1 S3 Block Public Access should be enabled",
                        "Description": "Ensure that S3 Block Public Access setting is enabled at the bucket level.",
                        "Severity": {"Label": "HIGH"},
                        "ProductName": "Security Hub",
                        "Resources": [{"Id": f"arn:aws:s3:::{APP_NAME}-bucket"}],
                        "CreatedAt": datetime.now(timezone.utc).isoformat()
                    }]
                }
            })
        else:
            test_blocks = [
                {
                    "type": "header",
                    "text": {"type": "plain_text", "text": "🧪 【テスト通知】 セキュリティ・インシデント通知 疎通成功", "emoji": True},
                },
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": f"セキュリティ統合監視基盤 (`incident_handler`) からの疎通テストです。\n時刻: {datetime.now(JST).strftime('%Y-%m-%d %H:%M:%S JST')}"},
                },
            ]
            send_slack_message(test_blocks, "セキュリティ・インシデント通知 テスト疎通成功")

    return {"statusCode": 200, "body": "OK"}
