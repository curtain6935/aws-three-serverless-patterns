import json
import logging
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta
import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)

APP_NAME = os.environ.get("APP_NAME", "ecs-fargate-flask")
AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
SLACK_WEBHOOK_URL = os.environ.get("SLACK_WEBHOOK_URL", "").strip()
CLOUDFRONT_DOMAIN = os.environ.get("CLOUDFRONT_DOMAIN", "").strip()
CUSTOM_DOMAIN = os.environ.get("CUSTOM_DOMAIN", "").strip()
S3_BUCKET_NAME = os.environ.get("S3_BUCKET_NAME", "")
STATE_S3_KEY = "state/canary_status.json"

# Common utilities from Lambda Layer
from slack_notifier import JST, format_jst_now, send_slack_notification


def send_slack_alert(blocks, fallback_text):
    return send_slack_notification(blocks, fallback_text, category="canary")


def check_status_endpoint():
    """1. /healthz エンドポイントの死活確認 (ECS Fargate Flask コンテナの稼働検証)"""
    url = f"https://{CLOUDFRONT_DOMAIN}/healthz"
    headers = {
        "Host": CUSTOM_DOMAIN,
        "User-Agent": f"AWSWeb-CanaryProber/{APP_NAME}",
    }
    req = urllib.request.Request(url, headers=headers)
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            elapsed = time.time() - t0
            status_code = resp.status
            body = resp.read().decode("utf-8", errors="ignore")
            is_ok = (status_code == 200)
            return {
                "ok": is_ok,
                "status_code": status_code,
                "elapsed_ms": int(elapsed * 1000),
                "message": "Flask コンテナ正常稼働 (HTTP 200)" if is_ok else f"予期せぬステータス: HTTP {status_code}",
            }
    except urllib.error.HTTPError as he:
        elapsed = time.time() - t0
        return {
            "ok": False,
            "status_code": he.code,
            "elapsed_ms": int(elapsed * 1000),
            "message": f"HTTP エラー: {he.code} {he.reason}",
        }
    except Exception as e:
        elapsed = time.time() - t0
        return {
            "ok": False,
            "status_code": 0,
            "elapsed_ms": int(elapsed * 1000),
            "message": f"接続失敗: {str(e)}",
        }


def check_cognito_login_page():
    """2. Cognito ログイン画面表示確認 (Cognito Hosted UI 生存検証)"""
    class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    opener = urllib.request.build_opener(NoRedirectHandler)
    url = f"https://{CLOUDFRONT_DOMAIN}/login"
    headers = {
        "Host": CUSTOM_DOMAIN,
        "User-Agent": f"AWSWeb-CanaryProber/{APP_NAME}",
    }
    req = urllib.request.Request(url, headers=headers)
    t0 = time.time()
    cognito_url = None

    try:
        with opener.open(req, timeout=10) as resp:
            pass
    except urllib.error.HTTPError as he:
        if he.code in (301, 302):
            cognito_url = he.headers.get("Location")
        else:
            elapsed = time.time() - t0
            return {
                "ok": False,
                "status_code": he.code,
                "elapsed_ms": int(elapsed * 1000),
                "message": f"ログインリダイレクト失敗 (HTTP {he.code})",
            }
    except Exception as e:
        elapsed = time.time() - t0
        return {
            "ok": False,
            "status_code": 0,
            "elapsed_ms": int(elapsed * 1000),
            "message": f"接続失敗: {str(e)}",
        }

    if not cognito_url:
        elapsed = time.time() - t0
        return {
            "ok": False,
            "status_code": 0,
            "elapsed_ms": int(elapsed * 1000),
            "message": "Cognito への 302 リダイレクト Location ヘッダが取得できませんでした",
        }

    # 取得した Cognito Hosted UI URL へ GET して画面 HTML を検証
    try:
        cognito_req = urllib.request.Request(cognito_url, headers={"User-Agent": f"AWSWeb-CanaryProber/{APP_NAME}"})
        with urllib.request.urlopen(cognito_req, timeout=10) as c_resp:
            elapsed = time.time() - t0
            c_code = c_resp.status
            body = c_resp.read().decode("utf-8", errors="ignore")
            has_login_content = ("Sign in" in body or "Sign-in" in body or "cognito" in body.lower())
            is_ok = (c_code == 200 and has_login_content)
            return {
                "ok": is_ok,
                "status_code": c_code,
                "elapsed_ms": int(elapsed * 1000),
                "cognito_url_host": urllib.parse.urlparse(cognito_url).netloc,
                "message": "Cognito ログイン画面正常表示 (Hosted UI 200)" if is_ok else f"Cognito 画面検証失敗 (HTTP {c_code})",
            }
    except Exception as ce:
        elapsed = time.time() - t0
        return {
            "ok": False,
            "status_code": 0,
            "elapsed_ms": int(elapsed * 1000),
            "message": f"Cognito Hosted UI 取得エラー: {str(ce)}",
        }


def get_previous_state(s3_client):
    if not S3_BUCKET_NAME:
        return "UNKNOWN"
    try:
        resp = s3_client.get_object(Bucket=S3_BUCKET_NAME, Key=STATE_S3_KEY)
        data = json.loads(resp["Body"].read().decode("utf-8"))
        return data.get("last_status", "UNKNOWN")
    except Exception:
        return "UNKNOWN"


def save_current_state(s3_client, status, details):
    if not S3_BUCKET_NAME:
        return
    try:
        payload = {
            "last_status": status,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "details": details,
        }
        s3_client.put_object(
            Bucket=S3_BUCKET_NAME,
            Key=STATE_S3_KEY,
            Body=json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"),
            ContentType="application/json",
        )
    except Exception as e:
        logger.warning(f"Could not save canary state to S3: {e}")


def lambda_handler(event, context):
    logger.info("Starting Canary Prober: checking /healthz and Cognito login page...")
    s3 = boto3.client("s3", region_name=AWS_REGION)

    status_res = check_status_endpoint()
    login_res = check_cognito_login_page()

    if event and event.get("simulate_failure"):
        logger.info("Simulating canary failure for testing...")
        status_res = {
            "ok": False,
            "status_code": 503,
            "elapsed_ms": 12,
            "message": "[テスト擬似障害] HTTP 503 Service Unavailable (ECS コンテナ停止想定)",
        }

    all_healthy = status_res["ok"] and login_res["ok"]
    current_status = "HEALTHY" if all_healthy else "UNHEALTHY"

    prev_status = get_previous_state(s3)
    logger.info(f"Canary probe results: /healthz={status_res['ok']} ({status_res['elapsed_ms']}ms), login={login_res['ok']} ({login_res['elapsed_ms']}ms) => {current_status} (Prev: {prev_status})")

    details = {
        "status_check": status_res,
        "login_check": login_res,
        "probed_at": format_jst_now(),
        "custom_domain": CUSTOM_DOMAIN,
    }

    # 1. 異常発生時の即時通知
    if not all_healthy:
        logger.error(f"Canary probe detected failure: status_check={status_res}, login_check={login_res}")
        blocks = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": f"🚨 【外形死活監視アラート】{APP_NAME} サービス異常検知",
                    "emoji": True,
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"*検知時刻:* `{format_jst_now()}`\n"
                        f"*対象サービス:* `https://{CUSTOM_DOMAIN}` (CloudFront ➔ ALB ➔ ECS)\n"
                        f"利用者がアクセスできない障害が発生している可能性があります。"
                    ),
                },
            },
            {"type": "divider"},
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"*🔍 死活プローブ診断結果:*\n"
                        f"• *Flask コンテナ (/healthz):* {'✅ 正常' if status_res['ok'] else '❌ *異常*'} - `{status_res['message']}` ({status_res['elapsed_ms']} ms)\n"
                        f"• *Cognito ログイン画面 (Hosted UI):* {'✅ 正常' if login_res['ok'] else '❌ *異常*'} - `{login_res['message']}` ({login_res['elapsed_ms']} ms)"
                    ),
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"💡 *対処方法:*\n"
                        f"• `make logs-ecs` または `make logs-web` で直近のコンテナクラッシュログを確認\n"
                        f"• `make deploy-app` でコンテナサービスの強制再デプロイを実行"
                    ),
                },
            },
        ]
        fallback = f"🚨 【外形死活監視アラート】{APP_NAME} サービス異常 (/healthz: {'OK' if status_res['ok'] else 'NG'}, Login: {'OK' if login_res['ok'] else 'NG'})"
        send_slack_alert(blocks, fallback)

    # 2. 障害からの自動復旧通知 (前回 UNHEALTHY ➔ 今回 HEALTHY)
    elif prev_status == "UNHEALTHY" and all_healthy:
        logger.info("Canary probe detected recovery! Sending recovery notice to Slack...")
        blocks = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": f"✅ 【外形死活監視復旧】{APP_NAME} サービス正常復帰",
                    "emoji": True,
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"*復旧確認時刻:* `{format_jst_now()}`\n"
                        f"*対象サービス:* `https://{CUSTOM_DOMAIN}`\n"
                        f"コンテナの応答 (`/healthz`) および Cognito ログイン画面の両方が正常に回復しました。"
                    ),
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"• *Flask コンテナ (/healthz):* ✅ `200 OK` ({status_res['elapsed_ms']} ms)\n"
                        f"• *Cognito ログイン画面:* ✅ `Hosted UI 正常表示` ({login_res['elapsed_ms']} ms)"
                    ),
                },
            },
        ]
        fallback = f"✅ 【外形死活監視復旧】{APP_NAME} サービスが正常に回復しました"
        send_slack_alert(blocks, fallback)

    # 状態を S3 に保存
    save_current_state(s3, current_status, details)

    return {
        "statusCode": 200 if all_healthy else 500,
        "healthy": all_healthy,
        "status_check": status_res,
        "login_check": login_res,
    }
