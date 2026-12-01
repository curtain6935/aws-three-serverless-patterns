import datetime
import json
import logging
import os
import platform
import sys
import threading
import time
import urllib.parse
from flask import Flask, jsonify, redirect, render_template, request, Response

# Cognito 認証ヘルパーモジュール
from cognito_auth import cognito_auth, get_current_user, require_auth

# ロギング設定
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("ecs_fargate_flask")

app = Flask(__name__)
cognito_auth.init_app(app)

# 環境変数
VERSION = os.environ.get("APP_VERSION", "1.0.0")
ENVIRONMENT = os.environ.get("APP_ENV", "production")
APP_URL = os.environ.get("APP_URL", "").strip()

# ビルド情報の読み込み
BUILD_INFO_PATH = os.path.join(os.path.dirname(__file__), "build_info.json")
BUILD_INFO = {}
if os.path.exists(BUILD_INFO_PATH):
    try:
        with open(BUILD_INFO_PATH, "r", encoding="utf-8") as f:
            BUILD_INFO = json.load(f)
    except Exception as e:
        logger.warning(f"Failed to read build_info.json: {e}")

# ==============================================================================
# 常時稼働 (No cgroup freeze) を実証するバックグラウンドワーカースレッド
# Lambda では return 200 後に即座にプロセスが凍結されるが、ECS Fargate では常に動作し続ける
# ==============================================================================
BACKGROUND_STATS = {
    "started_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "ticks": 0,
    "tasks_processed": 0,
    "is_running": True,
}

def _background_worker_loop():
    logger.info("Starting background worker thread (proving no cgroup freeze)...")
    while True:
        try:
            time.sleep(1)
            BACKGROUND_STATS["ticks"] += 1
            if BACKGROUND_STATS["ticks"] % 5 == 0:
                BACKGROUND_STATS["tasks_processed"] += 1
        except Exception as e:
            logger.error(f"Error in background worker: {e}")

# バックグラウンドデーモンスレッドの起動
_worker_thread = threading.Thread(target=_background_worker_loop, daemon=True)
_worker_thread.start()


@app.after_request
def add_security_and_deployment_headers(response):
    response.headers["x-deployment-source"] = str(BUILD_INFO.get("ci_platform", "Local / Manual"))
    response.headers["x-git-commit"] = str(BUILD_INFO.get("git_commit", "unknown"))
    response.headers["x-deployment-time"] = str(BUILD_INFO.get("deployed_at", "unknown"))
    response.headers["x-execution-env"] = "Amazon ECS on AWS Fargate (Always-on / No Freeze)"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains; preload"
    return response


def get_client_ip():
    # CloudFront / ALB 経由の IP を取得
    x_forwarded_for = request.headers.get("X-Forwarded-For")
    if x_forwarded_for:
        return x_forwarded_for.split(",")[0].strip()
    return request.remote_addr or "127.0.0.1"


@app.route("/")
def index():
    user = get_current_user()
    if cognito_auth.enabled:
        if not user:
            if cognito_auth.login_url:
                return redirect(cognito_auth.login_url, code=302)
            return Response("Authentication required (Cognito is enabled).", status=401, mimetype="text/plain")
        if not user.email_verified:
            return cognito_auth.render_unverified_email_error(user.email)

    system_info = {
        "version": VERSION,
        "environment": ENVIRONMENT,
        "app_url": APP_URL,
        "client_ip": get_client_ip(),
        "architecture": platform.machine(),
        "runtime": f"Python {sys.version.split()[0]} on {platform.system()}",
        "execution_platform": "Amazon ECS on AWS Fargate",
        "lifecycle_type": "Always-on Container (No cgroup freeze)",
        "cognito_auth_enabled": cognito_auth.enabled,
        "passkey_register_url": cognito_auth.passkey_add_url or "/register_passkey",
        "build_info": BUILD_INFO,
        "background_ticks": BACKGROUND_STATS["ticks"],
        "background_tasks": BACKGROUND_STATS["tasks_processed"],
    }
    user_info = {
        "sub": user.sub if user else "anonymous",
        "email": user.email if user else "anonymous@example.com",
        "username": user.username if user else "anonymous",
        "auth_method": "Cognito Managed Login (JWT)" if (user and cognito_auth.enabled) else "Disabled (Dev Mode)",
        "email_verified": user.email_verified if user else False,
    }
    return render_template("index.html", info=system_info, user=user_info)


@app.route("/login")
def login():
    if cognito_auth.login_url:
        return redirect(cognito_auth.login_url, code=302)
    return redirect("/", code=302)


@app.route("/register_passkey")
def register_passkey():
    """/register_passkey にアクセスされたら Passkey 登録 URL へリダイレクト"""
    if cognito_auth.passkey_add_url:
        return redirect(cognito_auth.passkey_add_url, code=302)
    return redirect("/", code=302)


@app.route("/oauth2/callback")
def oauth2_callback():
    code = request.args.get("code")
    error = request.args.get("error")
    if error:
        return jsonify({"error": error, "description": request.args.get("error_description")}), 400
    if not code:
        return jsonify({"error": "missing_code"}), 400

    token_url = f"https://{cognito_auth.domain}/oauth2/token"
    callback_url = f"{cognito_auth.app_url.rstrip('/')}/oauth2/callback"
    import urllib.request
    data = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "client_id": cognito_auth.client_id,
        "code": code,
        "redirect_uri": callback_url,
    }).encode("utf-8")

    req = urllib.request.Request(
        token_url,
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST"
    )
    try:
        with urllib.request.urlopen(req) as resp:
            token_data = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        logger.error(f"Failed to exchange code for tokens: {e}")
        return jsonify({"error": "token_exchange_failed", "details": str(e)}), 500

    id_token = token_data.get("id_token")
    if not id_token:
        return jsonify({"error": "missing_id_token"}), 500

    # Cookie に保存してトップへリダイレクト
    response = redirect("/", code=302)
    response.set_cookie(
        "cognito_id_token",
        id_token,
        max_age=3600,
        httponly=True,
        secure=True,
        samesite="Lax",
        path="/"
    )
    return response


@app.route("/healthz")
def healthz():
    return jsonify({
        "status": "healthy",
        "service": "ecs-fargate-flask",
        "background_ticks": BACKGROUND_STATS["ticks"],
        "background_tasks": BACKGROUND_STATS["tasks_processed"],
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }), 200


@app.route("/api/status")
def status():
    user = get_current_user()
    return jsonify({
        "status": "ok",
        "service": "ecs-fargate-flask",
        "version": VERSION,
        "environment": ENVIRONMENT,
        "build_info": BUILD_INFO,
        "client_ip": get_client_ip(),
        "architecture": platform.machine(),
        "runtime": f"Python {sys.version.split()[0]} on {platform.system()}",
        "execution_platform": "Amazon ECS on AWS Fargate",
        "lifecycle_type": "Always-on Container (No cgroup freeze)",
        "background_worker": {
            "ticks": BACKGROUND_STATS["ticks"],
            "tasks_processed": BACKGROUND_STATS["tasks_processed"],
            "started_at": BACKGROUND_STATS["started_at"],
            "freeze_detected": False,
        },
        "authenticated": user is not None,
        "user": user.email if user else None,
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    })


@app.route("/api/background-status")
def background_status():
    """常時稼働コンテナならではのバックグラウンドタスク進捗状況を返す"""
    return jsonify({
        "status": "running",
        "execution_platform": "Amazon ECS on AWS Fargate",
        "cgroup_freeze": False,
        "ticks": BACKGROUND_STATS["ticks"],
        "tasks_processed": BACKGROUND_STATS["tasks_processed"],
        "started_at": BACKGROUND_STATS["started_at"],
        "message": "Process runs continuously in background without freezing after HTTP responses."
    })


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
