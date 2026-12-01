import calendar
import json
import logging
import os
from datetime import datetime, timezone, timedelta
import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)

SLACK_WEBHOOK_URL = os.environ.get("SLACK_WEBHOOK_URL", "").strip()
APP_NAME = os.environ.get("APP_NAME", "flask-app")
AWS_REGION = os.environ.get("AWS_REGION", os.environ.get("AWS_DEFAULT_REGION", "us-east-1")).strip()
GLOBAL_REGION = os.environ.get("GLOBAL_AWS_REGION", os.environ.get("AWS_REGION", "us-east-1")).strip()
S3_BUCKET_NAME = os.environ.get("S3_BUCKET_NAME", "")
COGNITO_USER_POOL_ID = os.environ.get("COGNITO_USER_POOL_ID", "")
WAF_NAME = os.environ.get("WAF_NAME", f"{APP_NAME}-waf")
USD_JPY_RATE = float(os.environ.get("USD_JPY_RATE", "160.0"))
CLOUDFRONT_DIST_ID = os.environ.get("CLOUDFRONT_DIST_ID", "")
LAMBDA_FUNCTION_NAME = os.environ.get("LAMBDA_FUNCTION_NAME", "").strip()
ALB_ARN_SUFFIX = os.environ.get("ALB_ARN_SUFFIX", "").strip()
TARGET_GROUP_ARN_SUFFIX = os.environ.get("TARGET_GROUP_ARN_SUFFIX", "").strip()

# Common utilities from Lambda Layer
from slack_notifier import (
    JST,
    format_bytes,
    format_currency,
    format_jst_time,
    send_slack_notification,
)

def send_slack_message(blocks, fallback_text):
    return send_slack_notification(blocks, fallback_text, category="weekly_summary")

def get_cognito_users(cognito_client, pool_id):
    """Cognito User Pool から有効ユーザーおよびロック中ユーザーを取得"""
    active_users = []
    locked_users = []
    if not pool_id:
        return active_users, locked_users
    try:
        paginator = cognito_client.get_paginator("list_users")
        for page in paginator.paginate(UserPoolId=pool_id):
            for u in page.get("Users", []):
                email = None
                for attr in u.get("Attributes", []):
                    if attr.get("Name") == "email":
                        email = attr.get("Value")
                        break
                if not email:
                    email = u.get("Username")
                if email:
                    email_clean = email.lower().strip()
                    if u.get("Enabled", True):
                        active_users.append(email_clean)
                    else:
                        locked_users.append(email_clean)
    except Exception as e:
        logger.error(f"Failed to list Cognito users: {e}")
    return sorted(list(set(active_users))), sorted(list(set(locked_users)))

def get_weekly_traffic_metrics(cw_client, start_time, end_time):
    """
    直近 7 日間の CloudFront 総アクセス数、動的バックエンド（ALB / Lambda）処理数、S3 静的バイパス数を取得
    """
    metrics = {
        "cf_requests": 0,
        "cf_bytes_downloaded": 0,
        "cf_4xx_rate": 0.0,
        "cf_5xx_rate": 0.0,
        "dynamic_type": "None",
        "dynamic_requests": 0,
        "dynamic_duration_ms": 0.0,
        "dynamic_errors": 0,
        "lambda_duration_avg": 0.0,
        "lambda_duration_min": 0.0,
        "lambda_duration_max": 0.0,
        "static_bypass_requests": 0,
        "static_bypass_rate": 0.0,
    }

    # 1. CloudFront メトリクス (Region: GLOBAL_REGION で Global クエリ)
    if CLOUDFRONT_DIST_ID:
        try:
            cf_cw = boto3.client("cloudwatch", region_name=GLOBAL_REGION)
            queries = [
                {
                    "Id": "reqs",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/CloudFront",
                            "MetricName": "Requests",
                            "Dimensions": [
                                {"Name": "DistributionId", "Value": CLOUDFRONT_DIST_ID},
                                {"Name": "Region", "Value": "Global"},
                            ],
                        },
                        "Period": 604800,
                        "Stat": "Sum",
                    },
                    "ReturnData": True,
                },
                {
                    "Id": "bytes",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/CloudFront",
                            "MetricName": "BytesDownloaded",
                            "Dimensions": [
                                {"Name": "DistributionId", "Value": CLOUDFRONT_DIST_ID},
                                {"Name": "Region", "Value": "Global"},
                            ],
                        },
                        "Period": 604800,
                        "Stat": "Sum",
                    },
                    "ReturnData": True,
                },
                {
                    "Id": "err4xx",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/CloudFront",
                            "MetricName": "4xxErrorRate",
                            "Dimensions": [
                                {"Name": "DistributionId", "Value": CLOUDFRONT_DIST_ID},
                                {"Name": "Region", "Value": "Global"},
                            ],
                        },
                        "Period": 604800,
                        "Stat": "Average",
                    },
                    "ReturnData": True,
                },
                {
                    "Id": "err5xx",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/CloudFront",
                            "MetricName": "5xxErrorRate",
                            "Dimensions": [
                                {"Name": "DistributionId", "Value": CLOUDFRONT_DIST_ID},
                                {"Name": "Region", "Value": "Global"},
                            ],
                        },
                        "Period": 604800,
                        "Stat": "Average",
                    },
                    "ReturnData": True,
                },
            ]
            res = cf_cw.get_metric_data(
                MetricDataQueries=queries,
                StartTime=start_time,
                EndTime=end_time,
            )
            for r in res.get("MetricDataResults", []):
                vals = r.get("Values", [])
                val = vals[0] if vals else 0.0
                if r["Id"] == "reqs":
                    metrics["cf_requests"] = int(val)
                elif r["Id"] == "bytes":
                    metrics["cf_bytes_downloaded"] = int(val)
                elif r["Id"] == "err4xx":
                    metrics["cf_4xx_rate"] = float(val)
                elif r["Id"] == "err5xx":
                    metrics["cf_5xx_rate"] = float(val)
        except Exception as e:
            logger.error(f"Failed to fetch CloudFront metrics: {e}")

    # 2. ALB (ECS Fargate) または Lambda メトリクス
    if ALB_ARN_SUFFIX:
        metrics["dynamic_type"] = "ECS Fargate (ALB)"
        try:
            alb_cw = boto3.client("cloudwatch", region_name=AWS_REGION)
            queries = [
                {
                    "Id": "alb_reqs",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/ApplicationELB",
                            "MetricName": "RequestCount",
                            "Dimensions": [
                                {"Name": "LoadBalancer", "Value": ALB_ARN_SUFFIX},
                            ],
                        },
                        "Period": 604800,
                        "Stat": "Sum",
                    },
                    "ReturnData": True,
                },
                {
                    "Id": "alb_resp_time",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/ApplicationELB",
                            "MetricName": "TargetResponseTime",
                            "Dimensions": [
                                {"Name": "LoadBalancer", "Value": ALB_ARN_SUFFIX},
                            ],
                        },
                        "Period": 604800,
                        "Stat": "Average",
                    },
                    "ReturnData": True,
                },
                {
                    "Id": "alb_5xx",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/ApplicationELB",
                            "MetricName": "HTTPCode_Target_5XX_Count",
                            "Dimensions": [
                                {"Name": "LoadBalancer", "Value": ALB_ARN_SUFFIX},
                            ],
                        },
                        "Period": 604800,
                        "Stat": "Sum",
                    },
                    "ReturnData": True,
                },
            ]
            res = alb_cw.get_metric_data(
                MetricDataQueries=queries,
                StartTime=start_time,
                EndTime=end_time,
            )
            for r in res.get("MetricDataResults", []):
                vals = r.get("Values", [])
                val = vals[0] if vals else 0.0
                if r["Id"] == "alb_reqs":
                    metrics["dynamic_requests"] = int(val)
                elif r["Id"] == "alb_resp_time":
                    metrics["dynamic_duration_ms"] = round(float(val) * 1000.0, 2)
                elif r["Id"] == "alb_5xx":
                    metrics["dynamic_errors"] = int(val)
        except Exception as e:
            logger.error(f"Failed to fetch ALB metrics: {e}")

    elif LAMBDA_FUNCTION_NAME:
        metrics["dynamic_type"] = "Lambda"
        try:
            lambda_cw = boto3.client("cloudwatch", region_name=AWS_REGION)
            queries = [
                {
                    "Id": "invocations",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/Lambda",
                            "MetricName": "Invocations",
                            "Dimensions": [
                                {"Name": "FunctionName", "Value": LAMBDA_FUNCTION_NAME},
                            ],
                        },
                        "Period": 604800,
                        "Stat": "Sum",
                    },
                    "ReturnData": True,
                },
                {
                    "Id": "duration_avg",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/Lambda",
                            "MetricName": "Duration",
                            "Dimensions": [
                                {"Name": "FunctionName", "Value": LAMBDA_FUNCTION_NAME},
                            ],
                        },
                        "Period": 604800,
                        "Stat": "Average",
                    },
                    "ReturnData": True,
                },
                {
                    "Id": "duration_min",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/Lambda",
                            "MetricName": "Duration",
                            "Dimensions": [
                                {"Name": "FunctionName", "Value": LAMBDA_FUNCTION_NAME},
                            ],
                        },
                        "Period": 604800,
                        "Stat": "Minimum",
                    },
                    "ReturnData": True,
                },
                {
                    "Id": "duration_max",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/Lambda",
                            "MetricName": "Duration",
                            "Dimensions": [
                                {"Name": "FunctionName", "Value": LAMBDA_FUNCTION_NAME},
                            ],
                        },
                        "Period": 604800,
                        "Stat": "Maximum",
                    },
                    "ReturnData": True,
                },
                {
                    "Id": "errors",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/Lambda",
                            "MetricName": "Errors",
                            "Dimensions": [
                                {"Name": "FunctionName", "Value": LAMBDA_FUNCTION_NAME},
                            ],
                        },
                        "Period": 604800,
                        "Stat": "Sum",
                    },
                    "ReturnData": True,
                },
            ]
            res = lambda_cw.get_metric_data(
                MetricDataQueries=queries,
                StartTime=start_time,
                EndTime=end_time,
            )
            for r in res.get("MetricDataResults", []):
                vals = r.get("Values", [])
                val = vals[0] if vals else 0.0
                if r["Id"] == "invocations":
                    metrics["dynamic_requests"] = int(val)
                elif r["Id"] == "duration_avg":
                    metrics["lambda_duration_avg"] = round(float(val), 2)
                    metrics["dynamic_duration_ms"] = round(float(val), 2)
                elif r["Id"] == "duration_min":
                    metrics["lambda_duration_min"] = round(float(val), 2)
                elif r["Id"] == "duration_max":
                    metrics["lambda_duration_max"] = round(float(val), 2)
                elif r["Id"] == "errors":
                    metrics["dynamic_errors"] = int(val)
        except Exception as e:
            logger.error(f"Failed to fetch Lambda metrics: {e}")

    # 3. S3 静的バイパスの算出
    if metrics["cf_requests"] > 0:
        metrics["static_bypass_requests"] = max(0, metrics["cf_requests"] - metrics["dynamic_requests"])
        metrics["static_bypass_rate"] = round((metrics["static_bypass_requests"] / metrics["cf_requests"]) * 100.0, 1)

    return metrics

def get_waf_metrics(cw_client, start_time, end_time):
    """WAF 週間ブロック数を取得"""
    metrics = {"blocked_requests": 0, "allowed_requests": 0}
    try:
        waf_cw = boto3.client("cloudwatch", region_name=GLOBAL_REGION)
        queries = [
            {
                "Id": "blocked",
                "MetricStat": {
                    "Metric": {
                        "Namespace": "AWS/WAFV2",
                        "MetricName": "BlockedRequests",
                        "Dimensions": [
                            {"Name": "WebACL", "Value": WAF_NAME},
                            {"Name": "Rule", "Value": "ALL"},
                        ],
                    },
                    "Period": 604800,
                    "Stat": "Sum",
                },
                "ReturnData": True,
            }
        ]
        res = waf_cw.get_metric_data(
            MetricDataQueries=queries,
            StartTime=start_time,
            EndTime=end_time,
        )
        for r in res.get("MetricDataResults", []):
            vals = r.get("Values", [])
            val = vals[0] if vals else 0.0
            if r["Id"] == "blocked":
                metrics["blocked_requests"] = int(val)
    except Exception as e:
        logger.error(f"Failed to fetch WAF metrics: {e}")
    return metrics

def get_cost_and_usage(ce_client, start_date, end_date):
    """Cost Explorer から直近 7 日間の AWS 概算利用料金を取得"""
    try:
        res = ce_client.get_cost_and_usage(
            TimePeriod={"Start": start_date, "End": end_date},
            Granularity="TOTAL",
            Metrics=["UnblendedCost"],
        )
        results = res.get("ResultsByTime", [])
        if results:
            amount_str = results[0].get("Total", {}).get("UnblendedCost", {}).get("Amount", "0.0")
            return float(amount_str)
    except Exception as e:
        logger.warning(f"Cost Explorer error (fallback to $0.00): {e}")
    return 0.0

def lambda_handler(event, context):
    logger.info(f"Weekly reporter invoked with event: {json.dumps(event)}")

    now_utc = datetime.now(timezone.utc)
    seven_days_ago = now_utc - timedelta(days=7)

    start_str = seven_days_ago.strftime("%Y-%m-%d")
    end_str = now_utc.strftime("%Y-%m-%d")

    # クライアント初期化
    cw_client = boto3.client("cloudwatch", region_name=AWS_REGION)
    ce_client = boto3.client("ce", region_name=GLOBAL_REGION)
    cognito_client = boto3.client("cognito-idp", region_name=AWS_REGION)

    # 1. メトリクス収集
    traffic = get_weekly_traffic_metrics(cw_client, seven_days_ago, now_utc)
    waf = get_waf_metrics(cw_client, seven_days_ago, now_utc)
    cost_usd = get_cost_and_usage(ce_client, start_str, end_str)
    cost_jpy = cost_usd * USD_JPY_RATE
    active_users, locked_users = get_cognito_users(cognito_client, COGNITO_USER_POOL_ID)

    # 2. 動的処理数の説明テキスト（Lambda の場合は平均・最小・最長を出力）
    if traffic["dynamic_type"] == "Lambda":
        dynamic_detail = (
            f"• *動的処理数 (Lambda)*: *`{traffic['dynamic_requests']:,} invocations`*\n"
            f"  └ ⏱️ *動作時間*: 平均 *`{traffic['lambda_duration_avg']} ms`* | "
            f"最小 *`{traffic['lambda_duration_min']} ms`* | "
            f"最長 *`{traffic['lambda_duration_max']} ms`*"
        )
    elif traffic["dynamic_type"] == "ECS Fargate (ALB)":
        dynamic_detail = (
            f"• *動的処理数 (ECS Fargate (ALB))*: *`{traffic['dynamic_requests']:,} reqs`* "
            f"(_平均応答: `{traffic['dynamic_duration_ms']} ms`_)"
        )
    else:
        dynamic_detail = f"• *動的処理数*: *`{traffic['dynamic_requests']:,} reqs`*"

    # 3. Slack Block Kit メッセージの構築
    period_label = f"{seven_days_ago.strftime('%Y/%m/%d')} 〜 {now_utc.strftime('%Y/%m/%d')}"

    blocks = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"📊 【週次サマリーレポート】{APP_NAME}",
                "emoji": True,
            },
        },
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": f"📅 *集計期間*: {period_label} | 🕒 *レポート生成*: {datetime.now(JST).strftime('%Y-%m-%d %H:%M:%S JST')}",
                }
            ],
        },
        {"type": "divider"},
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"📈 *週間アクセス数 & トラフィック統計*\n"
                    f"• *CloudFront 週間総アクセス数*: *`{traffic['cf_requests']:,} reqs`*\n"
                    f"• *S3 静的バイパス数 (バックエンド不動)*: *`{traffic['static_bypass_requests']:,} reqs`* "
                    f"(_バイパス率: `{traffic['static_bypass_rate']}%`_ 🚀)\n"
                    f"{dynamic_detail}\n"
                    f"• *データ転送量 (Egress)*: `{format_bytes(traffic['cf_bytes_downloaded'])}`\n"
                    f"• *エラー率*: 4xx: `{traffic['cf_4xx_rate']:.2f}%` | 5xx: `{traffic['cf_5xx_rate']:.2f}%`"
                ),
            },
        },
        {
            "type": "section",
            "fields": [
                {
                    "type": "mrkdwn",
                    "text": f"🛡️ *WAF 防御遮断数*\n*`{waf['blocked_requests']:,} 件`*",
                },
                {
                    "type": "mrkdwn",
                    "text": (
                        f"💰 *直近 7 日間 AWS 概算料金*\n"
                        f"*`{format_currency(cost_usd, cost_jpy)}`*"
                    ),
                },
            ],
        },
    ]

    # Cognito ユーザー情報がある場合
    if COGNITO_USER_POOL_ID:
        blocks.append(
            {
                "type": "section",
                "fields": [
                    {
                        "type": "mrkdwn",
                        "text": f"👥 *Cognito 有効ユーザー*\n*`{len(active_users)} 名`*",
                    },
                    {
                        "type": "mrkdwn",
                        "text": f"🔒 *ロック中ユーザー*\n*`{len(locked_users)} 名`*",
                    },
                ],
            }
        )

    blocks.append(
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": "💡 _静的アセット（robots.txt, favicon, CSS, 画像等）は S3 から直返却され、バックエンドの無駄な起動・負荷を自動抑制しています。_",
                }
            ],
        }
    )

    fallback_text = (
        f"📊 【週次レポート】{APP_NAME}: 週間総アクセス数 {traffic['cf_requests']:,} 件 "
        f"(S3バイパス: {traffic['static_bypass_requests']:,} 件, 動的: {traffic['dynamic_requests']:,} 件) "
        f"費用 {format_currency(cost_usd, cost_jpy)}"
    )

    result = send_slack_message(blocks, fallback_text)
    logger.info(f"Weekly report notification result: {result}")

    return {
        "statusCode": 200,
        "traffic_metrics": traffic,
        "waf_metrics": waf,
        "cost_usd": cost_usd,
        "notification_result": result,
    }
