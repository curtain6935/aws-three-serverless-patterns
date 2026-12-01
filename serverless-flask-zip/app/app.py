import base64
import json
import os
import platform
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from flask import Flask, jsonify, redirect, render_template, request, session

# 1. JWT / PyJWKClient のインポート (Cognito 認証有効時は必須、無効時は任意)
try:
    import jwt
    from jwt import PyJWKClient
except ImportError:
    jwt = None
    PyJWKClient = None

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "default-insecure-secret-key-change-me")

VERSION = os.getenv("APP_VERSION", "v1.0.0")
ENVIRONMENT = os.getenv("ENVIRONMENT", "production")
ENABLE_COGNITO_AUTH = os.getenv("ENABLE_COGNITO_AUTH", "false").lower() in ("true", "1", "yes")
COGNITO_DOMAIN = os.getenv("COGNITO_DOMAIN", "")
COGNITO_CLIENT_ID = os.getenv("COGNITO_CLIENT_ID", "")
COGNITO_CLIENT_SECRET = os.getenv("COGNITO_CLIENT_SECRET", "")
COGNITO_USER_POOL_ID = os.getenv("COGNITO_USER_POOL_ID", "")
AWS_REGION = os.getenv("AWS_REGION", os.getenv("AWS_DEFAULT_REGION", "us-east-1"))
APP_URL = os.getenv("APP_URL", "").rstrip("/")

# Cognito 認証が有効なのに jwt/PyJWKClient が存在しない場合は初期化フェーズで即座にエラー終了
if ENABLE_COGNITO_AUTH and (jwt is None or PyJWKClient is None):
    print("[FATAL] ENABLE_COGNITO_AUTH=true requires PyJWT and cryptography, but failed to import.", file=sys.stderr, flush=True)
    sys.exit(1)

# Cognito JWKS クライアント (RS256 電子署名公開鍵の自動取得・キャッシュ)
JWKS_CLIENT = None
if ENABLE_COGNITO_AUTH and COGNITO_USER_POOL_ID and PyJWKClient:
    jwks_url = f"https://cognito-idp.{AWS_REGION}.amazonaws.com/{COGNITO_USER_POOL_ID}/.well-known/jwks.json"
    JWKS_CLIENT = PyJWKClient(jwks_url, cache_jwk_set=True, lifespan=3600)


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
    """Cognito Managed Login (パスワードレス: WebAuthn / Email OTP) のログイン URL"""
    if not COGNITO_DOMAIN or not COGNITO_CLIENT_ID:
        return "#"
    base_app = APP_URL if APP_URL else request.host_url.rstrip("/")
    redirect_uri = f"{base_app}/oauth2/callback"
    return (
        f"https://{COGNITO_DOMAIN}/login"
        f"?client_id={COGNITO_CLIENT_ID}"
        f"&response_type=code"
        f"&scope=email+openid+profile"
        f"&redirect_uri={urllib.parse.quote(redirect_uri, safe='')}"
    )


def get_passkey_register_url() -> str:
    """Cognito Managed Login v2 の Passkey 登録 URL"""
    if not COGNITO_DOMAIN or not COGNITO_CLIENT_ID:
        return "#"
    base_app = APP_URL if APP_URL else request.host_url.rstrip("/")
    redirect_uri = f"{base_app}/"
    return (
        f"https://{COGNITO_DOMAIN}/passkeys/add"
        f"?client_id={COGNITO_CLIENT_ID}"
        f"&redirect_uri={urllib.parse.quote(redirect_uri, safe='')}"
    )


def verify_cognito_jwt(token: str) -> dict:
    """
    Cognito JWT を電子署名 (RS256)・有効期限・Issuer・Audience/ClientId にて厳格検証。
    署名検証に失敗した場合、またはクレームが不正な場合は例外を送出する。
    """
    if not JWKS_CLIENT:
        raise ValueError("JWKS client is not initialized (COGNITO_USER_POOL_ID missing)")

    # 1. 未検証ヘッダーの kid から Cognito の署名用公開鍵 (JWKS) を取得
    signing_key = JWKS_CLIENT.get_signing_key_from_jwt(token)

    # 2. トークン種別 (id / access) に応じたクレーム検証
    unverified = jwt.decode(token, options={"verify_signature": False})
    token_use = unverified.get("token_use", "id")
    issuer = f"https://cognito-idp.{AWS_REGION}.amazonaws.com/{COGNITO_USER_POOL_ID}"

    if token_use == "access":
        decoded = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            issuer=issuer,
            options={"verify_exp": True, "verify_iss": True, "verify_aud": False},
        )
        if decoded.get("client_id") != COGNITO_CLIENT_ID:
            raise ValueError(f"client_id mismatch in access token: {decoded.get('client_id')}")
    else:
        # id_token
        decoded = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            issuer=issuer,
            audience=COGNITO_CLIENT_ID,
            options={"verify_exp": True, "verify_iss": True, "verify_aud": True},
        )

    return decoded


def extract_cognito_user():
    """
    Cognito 認証情報を読み取り、ユーザー情報を抽出する。
    1. セッション Cookie (Managed Login コールバックで保存した ID Token)
    2. リクエストヘッダー: Authorization: Bearer <JWT>

    ※ 署名なしデコードやヘッダー偽装による認証バイパスは完全に排除し、
       JWKS 公開鍵による RS256 電子署名および有効期限・Issuer・Audience を厳格検証する。
    """
    headers = request.headers

    session_id_token = session.get("id_token")
    auth_header = headers.get("authorization", "")

    jwt_token = None
    auth_method = "None"
    key_id = "None"

    if session_id_token:
        jwt_token = session_id_token
        auth_method = "Cognito Session (Passwordless OAuth2 Cookie)"
    elif auth_header.lower().startswith("bearer "):
        jwt_token = auth_header[7:].strip()
        auth_method = "Authorization Bearer JWT"

    claims = {}
    is_authenticated = False

    if jwt_token:
        try:
            unverified_header = jwt.get_unverified_header(jwt_token)
            key_id = unverified_header.get("kid", "None")
            claims = verify_cognito_jwt(jwt_token)
            is_authenticated = True
        except Exception as e:
            client_ip = get_client_ip()
            print(f"[AUTH_FAILURE] JWT validation failed from IP {client_ip}: {e}", file=sys.stderr, flush=True)
            claims = {}
            is_authenticated = False
            auth_method = f"Invalid Token ({e})"

    user_sub = claims.get("sub", "anonymous-sub") if is_authenticated else "N/A"
    user_email = claims.get("email") or claims.get("cognito:username") or "anonymous@example.com"
    username = (
        claims.get("cognito:username")
        or claims.get("email")
        or (user_sub if user_sub != "anonymous-sub" else "Guest / Unauthenticated")
    ) if is_authenticated else "Guest / Unauthenticated"

    return {
        "is_authenticated": is_authenticated,
        "username": username,
        "email": user_email if is_authenticated else "N/A",
        "sub": user_sub if is_authenticated else "N/A",
        "key_id": key_id,
        "auth_method": auth_method if is_authenticated else "Unauthenticated (Direct)",
        "claims_summary": {k: v for k, v in claims.items() if k not in ["exp", "iat", "auth_time"]} if claims else None
    }


@app.before_request
def enforce_cognito_auth():
    """
    enable_cognito_auth = True の場合、未認証アクセスを遮断 / ログイン画面へ強制リダイレクト。
    """
    if not ENABLE_COGNITO_AUTH:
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

    user = extract_cognito_user()
    if not user["is_authenticated"]:
        # API 呼び出し (JSON 要求) の場合は 401 Unauthorized を返却
        if request.path.startswith("/api/") or "application/json" in request.headers.get("Accept", ""):
            return jsonify({
                "error": "Unauthorized",
                "message": "Cognito passwordless authentication is required. Please login first.",
                "client_ip": get_client_ip(),
                "login_url": get_cognito_login_url()
            }), 401

        # 通常のブラウザアクセスは Cognito Managed Login 画面へ 302 リダイレクト
        return redirect(get_cognito_login_url())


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

    token_url = f"https://{COGNITO_DOMAIN}/oauth2/token"
    base_app = APP_URL if APP_URL else request.host_url.rstrip("/")
    redirect_uri = f"{base_app}/oauth2/callback"

    headers = {
        "Content-Type": "application/x-www-form-urlencoded"
    }
    body_data = {
        "grant_type": "authorization_code",
        "client_id": COGNITO_CLIENT_ID,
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
