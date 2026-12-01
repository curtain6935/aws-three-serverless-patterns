import base64
import json
import os
import platform
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from flask import Flask, jsonify, redirect, render_template, request, session

# Cognito 認証ヘルパーモジュール (LWA / コンテナ用)
from cognito_auth import cognito_auth, get_current_user, require_auth

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "default-insecure-secret-key-change-me")
cognito_auth.init_app(app)
ENABLE_COGNITO_AUTH = cognito_auth.enabled

VERSION = os.getenv("APP_VERSION", "v1.0.0")
ENVIRONMENT = os.getenv("ENVIRONMENT", "production")
APP_URL = os.getenv("APP_URL", "").rstrip("/")


def get_build_info() -> dict:
    """CI/CD ビルド情報 (GitHub Actions / Forgejo Actions / Local) を取得する"""
    build_file = os.path.join(os.path.dirname(__file__), "build_info.json")
    if os.path.exists(build_file):
        try:
            with open(build_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "ci_platform": "Local / Manual",
        "git_commit": "dev-head",
        "git_branch": "local",
        "deployed_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC"),
        "deploy_method": "Docker Container Image",
    }


BUILD_INFO = get_build_info()


@app.after_request
def inject_custom_headers(response):
    """レスポンスヘッダーにデプロイ元プラットフォームとコミットIDを注入"""
    response.headers["x-deployment-source"] = str(BUILD_INFO.get("ci_platform", "Unknown"))
    response.headers["x-git-commit"] = str(BUILD_INFO.get("git_commit", "unknown"))
    response.headers["x-deployment-time"] = str(BUILD_INFO.get("deployed_at", "unknown"))
    return response


def get_client_ip() -> str:
    """クライアント（訪問者）の IP アドレスを取得する (CloudFront ヘッダー優先・偽装防止)"""
    # 1. CloudFront-Viewer-Address: <ip>:<port> (CloudFront が付与する最も信頼できる接続元)
    cf_viewer = request.headers.get("cloudfront-viewer-address")
    if cf_viewer:
        return cf_viewer.split(":")[0].strip()
    # 2. X-Forwarded-For (CloudFront は末尾に実際の接続元 IP を追加)
    xff = request.headers.get("x-forwarded-for")
    if xff:
        parts = [p.strip() for p in xff.split(",") if p.strip()]
        if parts:
            return parts[-1]
    return request.remote_addr or "Unknown"


def get_cognito_login_url() -> str:
    """Cognito Managed Login のログイン URL"""
    return cognito_auth.login_url or "#"


def get_passkey_register_url() -> str:
    """Cognito Managed Login v2 の Passkey 登録 URL"""
    return cognito_auth.passkey_add_url or "#"


def extract_cognito_user():
    """
    Cognito 認証ヘルパー経由でユーザー情報を安全に取得する。
    """
    user = get_current_user()
    if not user:
        return {
            "is_authenticated": False,
            "username": "Guest / Unauthenticated",
            "email": "N/A",
            "sub": "N/A",
            "key_id": "None",
            "auth_method": "Unauthenticated (Direct)",
            "claims_summary": None,
        }

    return {
        "is_authenticated": True,
        "username": user.username,
        "email": user.email,
        "sub": user.sub,
        "key_id": "JWKS-Verified",
        "auth_method": "Cognito Managed Login (JWKS Verified JWT)",
        "claims_summary": {k: v for k, v in user.claims.items() if k not in ["exp", "iat", "auth_time"]},
    }


@app.before_request
def verify_origin_secret():
    """
    CloudFront -> Lambda オリジン間認証 (X-Origin-Verify)
    ORIGIN_VERIFY_SECRET が設定されている場合、CloudFront 以外からの直接アクセスを遮断。
    """
    origin_verify_secret = os.getenv("ORIGIN_VERIFY_SECRET")
    if origin_verify_secret:
        header_val = request.headers.get("X-Origin-Verify")
        if header_val != origin_verify_secret:
            return jsonify({
                "error": "Forbidden",
                "message": "Direct access to origin is prohibited."
            }), 403


@app.before_request
def enforce_cognito_auth():
    """
    cognito_auth.enabled = True の場合、未認証アクセスを遮断 / ログイン画面へ強制リダイレクト。
    """
    if not cognito_auth.enabled:
        return None

    # ヘルスチェック、静的バイパス、OAuth2 コールバック等は認証免除
    exempt_paths = [
        "/healthz",
        "/robots.txt",
        "/favicon.ico",
        "/sitemap.xml",
        "/oauth2/callback",
        "/register_passkey",
        "/logout",
    ]
    if request.path in exempt_paths or request.path.startswith("/static/") or request.path.startswith("/.well-known/"):
        return None

    user = get_current_user()
    if not user:
        # API 呼び出し (JSON 要求) の場合は 401 Unauthorized を返却
        if request.path.startswith("/api/") or "application/json" in request.headers.get("Accept", ""):
            return jsonify({
                "error": "Unauthorized",
                "message": "Cognito passwordless authentication is required. Please login first.",
                "client_ip": get_client_ip(),
                "login_url": cognito_auth.login_url
            }), 401

        # 通常のブラウザアクセスは Cognito Managed Login 画面へ 302 リダイレクト
        return redirect(cognito_auth.login_url)

    if not user.email_verified:
        return cognito_auth.render_unverified_email_error(user.email)


@app.route("/")
def index():
    now_str = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    client_ip = get_client_ip()
    user_info = extract_cognito_user()

    system_info = {
        "version": VERSION,
        "environment": ENVIRONMENT,
        "platform": platform.platform(),
        "architecture": platform.machine(),
        "python_version": sys.version.split()[0],
        "aws_lambda_function_name": os.getenv("AWS_LAMBDA_FUNCTION_NAME", "Local / Non-Lambda"),
        "aws_region": os.getenv("AWS_REGION", os.getenv("AWS_DEFAULT_REGION", "us-east-1")),
        "client_ip": client_ip,
        "time": now_str,
        "enable_cognito_auth": ENABLE_COGNITO_AUTH,
        "passkey_register_url": "/register_passkey",
        "build_info": BUILD_INFO,
    }
    return render_template("index.html", info=system_info, user=user_info)


@app.route("/register_passkey")
def register_passkey():
    """/register_passkey にアクセスされたら Passkey 登録 URL へリダイレクト"""
    passkey_url = get_passkey_register_url()
    return redirect(passkey_url)


@app.route("/oauth2/callback")
def oauth2_callback():
    """Cognito Managed Login からのコールバック (Authorization Code 交換)"""
    code = request.args.get("code")
    if not code:
        error_desc = request.args.get("error_description", "No code provided")
        return f"Authentication failed: {error_desc}", 400

    token_url = f"https://{cognito_auth.domain}/oauth2/token"
    base_app = APP_URL if APP_URL else request.host_url.rstrip("/")
    redirect_uri = f"{base_app}/oauth2/callback"

    headers = {
        "Content-Type": "application/x-www-form-urlencoded"
    }
    body_data = {
        "grant_type": "authorization_code",
        "client_id": cognito_auth.client_id,
        "code": code,
        "redirect_uri": redirect_uri
    }
    if COGNITO_CLIENT_SECRET:
        body_data["client_secret"] = COGNITO_CLIENT_SECRET

    try:
        data_bytes = urllib.parse.urlencode(body_data).encode("utf-8")
        req = urllib.request.Request(token_url, data=data_bytes, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            tokens = json.loads(resp.read().decode("utf-8"))
            session["id_token"] = tokens.get("id_token")
            session["access_token"] = tokens.get("access_token")
            session.permanent = True
    except Exception as e:
        return f"Failed to exchange token with Cognito: {e}", 500

    return redirect("/")


@app.route("/logout")
def logout():
    """セッション破棄および Cognito ログアウト"""
    session.clear()
    if COGNITO_DOMAIN and COGNITO_CLIENT_ID:
        base_app = APP_URL if APP_URL else request.host_url.rstrip("/")
        logout_uri = f"{base_app}/"
        logout_url = (
            f"https://{COGNITO_DOMAIN}/logout"
            f"?client_id={COGNITO_CLIENT_ID}"
            f"&logout_uri={urllib.parse.quote(logout_uri, safe='')}"
        )
        return redirect(logout_url)
    return redirect("/")


@app.route("/healthz")
def healthz():
    return jsonify({
        "status": "healthy",
        "timestamp": datetime.utcnow().isoformat() + "Z"
    }), 200


@app.route("/api/status")
def status():
    user_info = extract_cognito_user()
    return jsonify({
        "status": "ok",
        "service": "serverless-flask-lwa",
        "version": VERSION,
        "environment": ENVIRONMENT,
        "build_info": BUILD_INFO,
        "client_ip": get_client_ip(),
        "architecture": platform.machine(),
        "runtime": f"Python {sys.version.split()[0]} on {platform.system()}",
        "is_lambda": "AWS_LAMBDA_FUNCTION_NAME" in os.environ,
        "lambda_function_name": os.getenv("AWS_LAMBDA_FUNCTION_NAME", None),
        "cognito_auth_enforced": ENABLE_COGNITO_AUTH,
        "cognito_user": {
            "is_authenticated": user_info["is_authenticated"],
            "username": user_info["username"],
            "email": user_info["email"],
            "sub": user_info["sub"],
            "auth_method": user_info["auth_method"],
            "key_id": user_info["key_id"]
        },
        "timestamp": datetime.utcnow().isoformat() + "Z"
    }), 200


if __name__ == "__main__":
    port = int(os.getenv("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
