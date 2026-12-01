"""AWS Lambda 共通 Slack 通知・S3 監査ログ保存・ユーティリティモジュール

提供機能:
- send_slack_notification: Slack Block Kit メッセージの送信 (デバッグモード / ドライラン対応) および S3 への JSON ログ保存
- format_jst_time: ISO タイムスタンプ文字列、エポック秒/ミリ秒、または datetime オブジェクトを JST 形式文字列に変換
- format_jst_now: 現在時刻を JST 形式文字列で取得
- format_currency: USD 金額を為替レート換算の日本円 (JPY) 付きで整形表示
- format_bytes: 生のバイト数を人間可読な単位 (B, KB, MB, GB) に整形表示
"""

import json
import logging
import os
import urllib.request
from datetime import datetime, timedelta, timezone

try:
    import boto3
except ImportError:
    boto3 = None

logger = logging.getLogger()
logger.setLevel(logging.INFO)
_s3_client = None


def get_s3_client():
    """S3 クライアントをシングルトンで取得します。"""
    global _s3_client
    if _s3_client is None:
        if boto3 is None:
            raise RuntimeError("現在の環境で boto3 が利用できません。")
        _s3_client = boto3.client("s3")
    return _s3_client


JST = timezone(timedelta(hours=9))


def format_jst_time(iso_or_timestamp=None) -> str:
    """ISO タイムスタンプ文字列、Unix エポック (秒/ミリ秒)、または datetime オブジェクトを JST 文字列に変換します。

    引数が None の場合は現在の JST 時刻を返します。
    """
    if iso_or_timestamp is None:
        return datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S JST")

    try:
        if isinstance(iso_or_timestamp, datetime):
            dt = iso_or_timestamp
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(JST).strftime("%Y-%m-%d %H:%M:%S JST")

        if isinstance(iso_or_timestamp, (int, float)):
            # ミリ秒と秒を自動判別 (1e11 より大きい場合はミリ秒)
            ts = iso_or_timestamp / 1000.0 if iso_or_timestamp > 1e11 else iso_or_timestamp
            dt = datetime.fromtimestamp(ts, tz=timezone.utc)
            return dt.astimezone(JST).strftime("%Y-%m-%d %H:%M:%S JST")

        if isinstance(iso_or_timestamp, str):
            clean_str = str(iso_or_timestamp).strip()
            if not clean_str:
                return datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S JST")
            clean_str = clean_str.split(".")[0].replace("Z", "")
            dt = datetime.fromisoformat(clean_str).replace(tzinfo=timezone.utc)
            return dt.astimezone(JST).strftime("%Y-%m-%d %H:%M:%S JST")

        return str(iso_or_timestamp)
    except Exception:
        return str(iso_or_timestamp)


def format_jst_now() -> str:
    """現在の JST 時刻を整形済み文字列で返します。"""
    return format_jst_time(None)


def format_currency(amount_usd, usd_jpy_rate: float = 150.0) -> str:
    """USD 金額を受け取り、為替レート換算の日本円 (JPY) 付き文字列に整形します。"""
    if amount_usd is None:
        return "N/A"
    try:
        rate = float(os.environ.get("USD_JPY_RATE", usd_jpy_rate))
    except Exception:
        rate = usd_jpy_rate
    try:
        val = float(amount_usd)
        amount_jpy = int(round(val * rate))
        return f"${val:.2f} USD (約 {amount_jpy:,} 円)"
    except Exception:
        return str(amount_usd)


def format_bytes(num_bytes) -> str:
    """生のバイト数を人間可読な単位 (B, KB, MB, GB) の文字列に整形します。"""
    if num_bytes is None:
        return "N/A"
    try:
        num = float(num_bytes)
        if num < 1024:
            return f"{num:.0f} B"
        elif num < 1024 * 1024:
            return f"{num / 1024:.2f} KB"
        elif num < 1024 * 1024 * 1024:
            return f"{num / (1024 * 1024):.2f} MB"
        else:
            return f"{num / (1024 * 1024 * 1024):.2f} GB"
    except Exception:
        return str(num_bytes)


def is_debug_mode_enabled(explicit_debug_mode: bool = None, webhook_url: str = "") -> bool:
    """デバッグモード (Slack への HTTP POST を抑止し、S3 ログ記録のみ行う) が有効か判定します。"""
    if explicit_debug_mode is not None:
        return explicit_debug_mode

    env_val = os.environ.get("SLACK_DEBUG_MODE", "").strip().lower()
    if env_val in ("true", "1", "yes", "on"):
        return True

    if webhook_url.strip().lower() == "mock":
        return True

    return False


def send_slack_notification(
    blocks: list,
    fallback_text: str,
    category: str = "general",
    extra_meta: dict = None,
    s3_bucket: str = None,
    webhook_url: str = None,
    debug_mode: bool = None,
) -> dict:
    """Slack Webhook へ Block Kit メッセージを送信し、JSON ペイロードを S3 バケットへ監査ログとして保存します。

    デバッグモード (SLACK_DEBUG_MODE=true または debug_mode=True) をサポート:
    - 有効時、開発中のチャンネル通知過多を防ぐため Slack への HTTP POST をスキップ (ドライラン) します。
    - 送信予定だった生の JSON 通知は、テスト検証用に S3 (logs/notifications/) へそのまま保存されます。

    引数:
        blocks: Slack Block Kit のブロックオブジェクトリスト
        fallback_text: 通知のフォールバックテキスト (プッシュ通知・一覧表示用)
        category: 通知カテゴリ ('incident', 'canary', 'backup', 'weekly_summary' 等)
        extra_meta: 付加的な診断メタデータ辞書 (任意)
        s3_bucket: ログ保存先 S3 バケット名 (省略時は環境変数 S3_BUCKET_NAME)
        webhook_url: Slack Webhook URL (省略時は環境変数 SLACK_WEBHOOK_URL)
        debug_mode: True の場合、Slack POST をスキップして S3 ログ保存のみ実行

    戻り値:
        実行ステータス辞書: {"slack_sent": bool, "slack_status": int, "s3_log_key": str, "debug_mode": bool}
    """
    now_utc = datetime.now(timezone.utc)
    ts_str = now_utc.strftime("%Y%m%d_%H%M%S")
    date_path = now_utc.strftime("%Y/%m/%d")

    url = (webhook_url or os.environ.get("SLACK_WEBHOOK_URL", "")).strip()
    bucket = (s3_bucket or os.environ.get("S3_BUCKET_NAME", "")).strip()
    is_debug = is_debug_mode_enabled(debug_mode, url)

    slack_status = None
    slack_error = None
    slack_sent = False

    # 1. Slack Webhook への送信 (デバッグモード時はスキップ)
    if is_debug:
        logger.info(
            "[SLACK DEBUG MODE] Slack への HTTP POST をスキップしました (ドライラン)。カテゴリ: %s | フォールバック: %s",
            category,
            fallback_text,
        )
        slack_status = 200
        slack_sent = False
    elif url:
        payload = {
            "text": fallback_text,
            "blocks": blocks,
        }
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=10) as res:
                slack_status = res.status
                slack_sent = res.status == 200
                logger.info(
                    "Slack 通知の送信に成功しました (%s)。HTTP ステータス: %d",
                    category,
                    res.status,
                )
        except Exception as e:
            slack_error = str(e)
            logger.error("Slack 通知の送信に失敗しました (%s): %s", category, e)
    else:
        logger.info(
            "[ドライラン] SLACK_WEBHOOK_URL が設定されていません。カテゴリ: %s\n%s",
            category,
            json.dumps(blocks, ensure_ascii=False, indent=2),
        )

    # 2. JSON 通知ログを S3 へアーカイブ保存
    s3_log_key = None
    if bucket:
        s3_log_key = f"logs/notifications/{date_path}/{category}_{ts_str}.json"
        log_payload = {
            "timestamp": now_utc.isoformat(),
            "jst_timestamp": format_jst_time(now_utc),
            "category": category,
            "fallback_text": fallback_text,
            "debug_mode": is_debug,
            "slack_sent": slack_sent,
            "slack_status": slack_status,
            "slack_error": slack_error,
            "extra_meta": extra_meta or {},
            "blocks": blocks,
        }
        try:
            logger.info("Slack 通知ログを s3://%s/%s へ保存中...", bucket, s3_log_key)
            get_s3_client().put_object(
                Bucket=bucket,
                Key=s3_log_key,
                Body=json.dumps(log_payload, ensure_ascii=False, indent=2).encode("utf-8"),
                ContentType="application/json",
            )
        except Exception as e:
            logger.error("S3 への通知ログ保存に失敗しました: %s", e)
    else:
        logger.debug("S3_BUCKET_NAME が設定されていないため、S3 への通知ログ保存をスキップしました。")

    return {
        "slack_sent": slack_sent,
        "slack_status": slack_status,
        "s3_log_key": s3_log_key,
        "debug_mode": is_debug,
    }
