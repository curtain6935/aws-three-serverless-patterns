"""
AWS Lambda Payload Format v2.0 to WSGI Bridge with Boundary Security & JWT Verification.
Enables running standard Flask WSGI apps in Zip-packaged AWS Lambda with Defense-in-Depth security.
"""

import base64
import io
import json
import os
import sys
import urllib.parse
from app import app

# 1. JWT / PyJWKClient のインポート (Cognito 認証有効時は必須、無効時は任意)
try:
    import jwt
    from jwt import PyJWKClient
except ImportError:
    jwt = None
    PyJWKClient = None

# 環境設定
ENABLE_COGNITO_AUTH = os.environ.get("ENABLE_COGNITO_AUTH", "").lower() == "true"
COGNITO_DOMAIN = os.environ.get("COGNITO_DOMAIN", "").strip()
COGNITO_CLIENT_ID = os.environ.get("COGNITO_CLIENT_ID", "").strip()
COGNITO_USER_POOL_ID = os.environ.get("COGNITO_USER_POOL_ID", "").strip()
AWS_REGION = os.environ.get("AWS_REGION", "us-east-1").strip()
APP_URL = os.environ.get("APP_URL", "").strip()

# Cognito 認証が有効なのに jwt/PyJWKClient が存在しない場合は初期化フェーズで即座にエラー終了
if ENABLE_COGNITO_AUTH and (jwt is None or PyJWKClient is None):
    print("[FATAL] ENABLE_COGNITO_AUTH=true requires PyJWT and cryptography, but failed to import.", file=sys.stderr, flush=True)
    sys.exit(1)

# ログイン & Passkey 登録 URL
LOGIN_URL = ""
if COGNITO_DOMAIN and COGNITO_CLIENT_ID and APP_URL:
    LOGIN_URL = (
        f"https://{COGNITO_DOMAIN}/login?"
        f"client_id={COGNITO_CLIENT_ID}&response_type=code&scope=email+openid+profile&"
        f"redirect_uri={urllib.parse.quote(APP_URL + '/oauth2/callback', safe='')}"
    )

PASSKEY_REGISTER_URL = ""
if COGNITO_DOMAIN and COGNITO_CLIENT_ID and APP_URL:
    PASSKEY_REGISTER_URL = (
        f"https://{COGNITO_DOMAIN}/passkeys/add?"
        f"client_id={COGNITO_CLIENT_ID}&"
        f"redirect_uri={urllib.parse.quote(APP_URL + '/', safe='')}"
    )

# Cognito JWKS クライアント（キャッシュ有効化）
JWKS_CLIENT = None
if ENABLE_COGNITO_AUTH and COGNITO_USER_POOL_ID and PyJWKClient:
    jwks_url = f"https://cognito-idp.{AWS_REGION}.amazonaws.com/{COGNITO_USER_POOL_ID}/.well-known/jwks.json"
    JWKS_CLIENT = PyJWKClient(jwks_url, cache_jwk_set=True, lifespan=3600)


def get_build_info():
    """ビルド情報 (build_info.json) を読み込む"""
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
        "deployed_at": "Unknown",
        "deploy_method": "Direct",
    }


BUILD_INFO = get_build_info()


def inject_build_headers(resp):
    """レスポンスヘッダーにデプロイ元プラットフォームとコミットIDを注入"""
    if isinstance(resp, dict):
        if "headers" not in resp or resp["headers"] is None:
            resp["headers"] = {}
        resp["headers"]["x-deployment-source"] = str(BUILD_INFO.get("ci_platform", "Unknown"))
        resp["headers"]["x-git-commit"] = str(BUILD_INFO.get("git_commit", "unknown"))
        resp["headers"]["x-deployment-time"] = str(BUILD_INFO.get("deployed_at", "unknown"))
    return resp

# クライアントが送ってくる可能性のある偽装ヘッダー一覧（必ず削除または上書き）
UNTRUSTED_HEADERS = {
    "x-real-ip",
    "x-forwarded-user",
    "x-forwarded-email",
    "x-forwarded-preferred-username",
    "x-amzn-oidc-data",
    "x-amzn-oidc-identity",
    "x-cognito-username",
}


def parse_cookie_header(cookie_str):
    """Cookie 文字列をパースして辞書化"""
    cookies = {}
    if not cookie_str:
        return cookies
    for item in cookie_str.split(";"):
        item = item.strip()
        if "=" in item:
            k, v = item.split("=", 1)
            cookies[k.strip()] = v.strip()
    return cookies


def extract_jwt_token(headers, cookies_dict):
    """Authorization ヘッダーまたは Cookie から JWT トークンを抽出"""
    # 1. Authorization: Bearer <token>
    auth_header = headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()

    # 2. Cookie 内の id_token / access_token
    if "id_token" in cookies_dict:
        return cookies_dict["id_token"]
    if "access_token" in cookies_dict:
        return cookies_dict["access_token"]

    # 3. Flask セッション Cookie ('session') からのトークン復元
    session_cookie = cookies_dict.get("session")
    if session_cookie and app and app.secret_key:
        try:
            s = app.session_interface.get_signing_serializer(app)
            if s:
                sess_data = s.loads(session_cookie)
                if isinstance(sess_data, dict):
                    token = sess_data.get("id_token") or sess_data.get("access_token")
                    if token:
                        return token
        except Exception:
            pass

    return None


def verify_cognito_jwt(token):
    """
    Cognito JWT を電子署名・有効期限・Issuer・Audience/ClientId にて厳格検証。
    検証失敗時は例外を送出。
    """
    if not JWKS_CLIENT:
        raise ValueError("JWKS client is not initialized or user pool id missing")

    # 1. 未検証ヘッダーの kid から Cognito の署名用公開鍵を取得
    signing_key = JWKS_CLIENT.get_signing_key_from_jwt(token)

    # 2. トークン種別に応じたクレーム検証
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


def _lambda_handler_impl(event, context):
    # 1. Payload v2.0 リクエストコンテキスト解析
    http_ctx = event.get("requestContext", {}).get("http", {})
    method = http_ctx.get("method", "GET")
    raw_path = event.get("rawPath", "/")
    raw_query = event.get("rawQueryString", "")
    headers = event.get("headers", {}) or {}
    cookies = event.get("cookies", []) or []
    client_ip = http_ctx.get("sourceIp", "127.0.0.1")

    # 2. robots.txt / favicon.ico の Lambda 到達時フォールバック
    if raw_path == "/robots.txt":
        print(f'{client_ip} - - [{method}] "{raw_path}" 200 26 [STATIC_FALLBACK_ROBOTS]', flush=True)
        return {
            "statusCode": 200,
            "headers": {
                "content-type": "text/plain; charset=utf-8",
                "cache-control": "public, max-age=3600",
            },
            "body": "User-agent: *\nDisallow: /\n",
            "isBase64Encoded": False,
        }

    if raw_path == "/favicon.ico":
        favicon_bytes = None
        current_dir = os.path.dirname(__file__)
        for fav_cand in [
            os.path.join(current_dir, "static_assets", "favicon.ico"),
            os.path.join(current_dir, "favicon.ico"),
        ]:
            if os.path.isfile(fav_cand):
                try:
                    with open(fav_cand, "rb") as f:
                        favicon_bytes = f.read()
                    break
                except Exception:
                    pass

        if favicon_bytes:
            print(f'{client_ip} - - [{method}] "{raw_path}" 200 {len(favicon_bytes)} [STATIC_FALLBACK_FAVICON]', flush=True)
            return {
                "statusCode": 200,
                "headers": {
                    "content-type": "image/x-icon",
                    "cache-control": "public, max-age=86400",
                },
                "body": base64.b64encode(favicon_bytes).decode("ascii"),
                "isBase64Encoded": True,
            }
        print(f'{client_ip} - - [{method}] "{raw_path}" 204 0 [STATIC_FALLBACK_FAVICON_EMPTY]', flush=True)
        return {
            "statusCode": 204,
            "headers": {},
            "body": "",
            "isBase64Encoded": False,
        }

    # 3. /register_passkey の直接リダイレクト処理
    if raw_path == "/register_passkey" and PASSKEY_REGISTER_URL:
        print(f'{client_ip} - - [{method}] "{raw_path}" 302 0 [REDIRECT_PASSKEY]', flush=True)
        return {
            "statusCode": 302,
            "headers": {
                "location": PASSKEY_REGISTER_URL,
                "cache-control": "no-cache, no-store, must-revalidate",
            },
            "body": f'Redirecting to Passkey Registration: <a href="{PASSKEY_REGISTER_URL}">Register Passkey</a>',
            "isBase64Encoded": False,
        }

    # 3.5 CloudFront -> Lambda オリジン間認証 (X-Origin-Verify)
    origin_verify_secret = os.environ.get("ORIGIN_VERIFY_SECRET")
    if origin_verify_secret:
        temp_lower = {k.lower(): v for k, v in headers.items()}
        if temp_lower.get("x-origin-verify") != origin_verify_secret:
            print(f'[SECURITY_BLOCK] Missing or invalid X-Origin-Verify from {client_ip}', flush=True)
            return {
                "statusCode": 403,
                "headers": {"content-type": "application/json; charset=utf-8"},
                "body": json.dumps({"error": "Forbidden", "message": "Direct access to origin is prohibited."}),
                "isBase64Encoded": False,
            }

    # 4. クッキーの復元 & パース
    lower_headers = {k.lower(): v for k, v in headers.items()}
    if cookies and "cookie" not in lower_headers:
        cookie_header_val = "; ".join(cookies)
        headers["cookie"] = cookie_header_val
        lower_headers["cookie"] = cookie_header_val

    cookie_dict = parse_cookie_header(lower_headers.get("cookie", ""))

    # 5. クライアント偽装ヘッダーの完全無毒化 & X-Real-IP 注入
    # （クライアントから渡されたとしても必ず削除または上書き）
    clean_headers = {}
    for k, v in headers.items():
        if k.lower() not in UNTRUSTED_HEADERS:
            clean_headers[k] = v

    clean_headers["x-real-ip"] = client_ip
    lower_headers["x-real-ip"] = client_ip

    # 6. Cognito 有効時の境界認証ゲートウェイ（JWT 電子署名検証）
    verified_user = None
    exempt_paths = [
        "/healthz",
        "/oauth2/callback",
        "/sitemap.xml",
        "/.well-known/security.txt",
    ]

    is_exempt = raw_path in exempt_paths or raw_path.startswith("/static/")

    if ENABLE_COGNITO_AUTH and not is_exempt:
        jwt_token = extract_jwt_token(clean_headers, cookie_dict)
        auth_error_reason = None

        if not jwt_token:
            auth_error_reason = "Missing authentication token or session"
        else:
            try:
                verified_claims = verify_cognito_jwt(jwt_token)
                verified_user = {
                    "sub": verified_claims.get("sub", ""),
                    "email": verified_claims.get("email", ""),
                    "username": verified_claims.get("cognito:username") or verified_claims.get("username") or verified_claims.get("email", ""),
                }
            except Exception as e:
                auth_error_reason = f"JWT verification failed: {e}"

        # 認証失敗または偽装トークン時のブロック処理
        if auth_error_reason:
            print(
                f'[AUTH_FAILURE] client_ip={client_ip} method={method} path="{raw_path}" reason="{auth_error_reason}"',
                flush=True,
            )

            # API エンドポイントまたは JSON リクエストの場合は 401 Unauthorized
            is_api_request = (
                raw_path.startswith("/api/")
                or clean_headers.get("accept", "").startswith("application/json")
                or clean_headers.get("content-type", "").startswith("application/json")
            )

            if is_api_request:
                return {
                    "statusCode": 401,
                    "headers": {
                        "content-type": "application/json; charset=utf-8",
                        "cache-control": "no-cache, no-store, must-revalidate",
                    },
                    "body": json.dumps({
                        "error": "Unauthorized",
                        "message": "Authentication required or invalid security token.",
                        "client_ip": client_ip,
                        "deployment": BUILD_INFO,
                    }),
                    "isBase64Encoded": False,
                }

            # ブラウザアクセスの場合は Cognito パスワードレスログイン画面へ 302 リダイレクト
            target_login_url = LOGIN_URL or f"https://{COGNITO_DOMAIN}/login"
            return {
                "statusCode": 302,
                "headers": {
                    "location": target_login_url,
                    "cache-control": "no-cache, no-store, must-revalidate",
                },
                "body": f'Redirecting to login: <a href="{target_login_url}">Login</a>',
                "isBase64Encoded": False,
            }

    # 7. 認証成功時: oauth2-proxy 互換ヘッダーを注入
    if verified_user:
        clean_headers["x-forwarded-user"] = verified_user["sub"] or verified_user["username"]
        clean_headers["x-forwarded-email"] = verified_user["email"]
        clean_headers["x-forwarded-preferred-username"] = verified_user["username"]
        lower_headers["x-forwarded-user"] = clean_headers["x-forwarded-user"]
        lower_headers["x-forwarded-email"] = clean_headers["x-forwarded-email"]
        lower_headers["x-forwarded-preferred-username"] = clean_headers["x-forwarded-preferred-username"]

    # 8. リクエストボディのデコード
    body = event.get("body", "")
    is_b64 = event.get("isBase64Encoded", False)
    if is_b64 and body:
        body_bytes = base64.b64decode(body)
    elif body:
        body_bytes = body.encode("utf-8")
    else:
        body_bytes = b""

    # 外部公開ホスト名の決定 (CloudFront 経由時は APP_URL または X-Forwarded-Host を最優先)
    server_name = "localhost"
    if APP_URL:
        parsed_url = urllib.parse.urlparse(APP_URL)
        server_name = parsed_url.netloc or APP_URL
    elif "x-forwarded-host" in lower_headers:
        server_name = lower_headers["x-forwarded-host"].split(",")[0].strip()
    elif "host" in lower_headers:
        server_name = lower_headers["host"].split(":")[0]

    # 9. WSGI environ 辞書の構築 (PEP 3333 準拠)
    environ = {
        "REQUEST_METHOD": method,
        "SCRIPT_NAME": "",
        "PATH_INFO": urllib.parse.unquote(raw_path),
        "QUERY_STRING": raw_query,
        "SERVER_NAME": server_name,
        "SERVER_PORT": lower_headers.get("x-forwarded-port", "443"),
        "SERVER_PROTOCOL": http_ctx.get("protocol", "HTTP/1.1"),
        "wsgi.version": (1, 0),
        "wsgi.url_scheme": lower_headers.get("x-forwarded-proto", "https"),
        "wsgi.input": io.BytesIO(body_bytes),
        "wsgi.errors": sys.stderr,
        "wsgi.multithread": False,
        "wsgi.multiprocess": False,
        "wsgi.run_once": False,
        "CONTENT_LENGTH": str(len(body_bytes)),
        "REMOTE_ADDR": client_ip,
        "HTTP_X_REAL_IP": client_ip,
    }

    if "content-type" in lower_headers:
        environ["CONTENT_TYPE"] = lower_headers["content-type"]

    for k, v in clean_headers.items():
        k_upper = k.upper().replace("-", "_")
        if k_upper not in ("CONTENT_TYPE", "CONTENT_LENGTH"):
            environ[f"HTTP_{k_upper}"] = v

    environ["HTTP_HOST"] = server_name
    environ["HTTP_X_FORWARDED_PROTO"] = lower_headers.get("x-forwarded-proto", "https")

    # 10. WSGI レスポンスの収集
    response_headers = []
    status_code_container = [200]

    def start_response(status, headers_list, exc_info=None):
        status_code_container[0] = int(status.split()[0])
        response_headers.extend(headers_list)
        return lambda data: None

    app_iter = app(environ, start_response)
    resp_body = b"".join(app_iter)
    if hasattr(app_iter, "close"):
        app_iter.close()

    # 11. Payload v2.0 レスポンス構築
    resp_cookies = []
    out_headers = {}
    for k, v in response_headers:
        if k.lower() == "set-cookie":
            resp_cookies.append(v)
        else:
            out_headers[k] = v

    # 12. テキスト vs バイナリの判定
    try:
        final_body = resp_body.decode("utf-8")
        is_encoded = False
    except UnicodeDecodeError:
        final_body = base64.b64encode(resp_body).decode("ascii")
        is_encoded = True

    response = {
        "statusCode": status_code_container[0],
        "headers": out_headers,
        "body": final_body,
        "isBase64Encoded": is_encoded,
    }
    if resp_cookies:
        response["cookies"] = resp_cookies

    # リアルタイムアクセスログ出力 (CloudWatch Logs 用)
    print(
        f'{client_ip} - - [{method}] "{raw_path}" {status_code_container[0]} {len(resp_body)}',
        flush=True,
    )

    return response


def lambda_handler(event, context):
    """ビルド情報・デプロイ元プラットフォームヘッダーを注入する公開ハンドラー"""
    resp = _lambda_handler_impl(event, context)
    return inject_build_headers(resp)
