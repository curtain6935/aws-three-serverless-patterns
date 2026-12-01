"""
Cognito 認証ヘルパーモジュール (cognito_auth.py)

このモジュールは、LWA (Lambda Web Adapter) および ECS Fargate / ECR 環境において、
Flask アプリケーション開発者が JWT の内部仕様 (JWKS, RS256, exp, iss, aud, email_verified)
を詳細に知らなくても、安全に暗号検証されたユーザー情報を取得できるようにする支援ライブラリです。

使い方 (app.py 側):
--------------------------------------------------
from cognito_auth import get_current_user, require_auth, cognito_auth

@app.route("/")
def index():
    user = get_current_user() # 現在のユーザー情報を取得 (未認証なら None)
    if not user:
        return redirect(cognito_auth.login_url)
    return f"こんにちは、{user.email} さん (ID: {user.sub})"

@app.route("/dashboard")
@require_auth
def dashboard(user):
    # require_auth を付けると未認証時は自動でログイン画面へ 302 リダイレクトされ、
    # 認証済みユーザー情報が引数 'user' に注入されます
    return f"ダッシュボード: {user.email}"
--------------------------------------------------
"""

from functools import wraps
import json
import logging
import os
import sys
import urllib.parse
from flask import Response, g, has_request_context, redirect, request

logger = logging.getLogger("cognito_auth")

try:
    import jwt
    from jwt import PyJWKClient
except ImportError:
    jwt = None
    PyJWKClient = None


class AuthenticatedUser:
    """暗号署名検証を通過した信頼できるユーザーオブジェクト"""

    def __init__(self, claims: dict):
        self._claims = claims
        self.sub = str(claims.get("sub", ""))
        self.email = str(claims.get("email") or claims.get("cognito:username") or self.sub)
        self.username = str(claims.get("cognito:username") or self.email)
        self.email_verified = bool(claims.get("email_verified", True))
        self.is_authenticated = True

    @property
    def claims(self) -> dict:
        """生の全クレーム辞書"""
        return self._claims

    def get(self, key, default=None):
        return self._claims.get(key, default)

    def __getitem__(self, item):
        return self._claims[item]

    def __contains__(self, item):
        return item in self._claims

    def __repr__(self):
        return f"<AuthenticatedUser email='{self.email}' sub='{self.sub}'>"


class CognitoAuth:
    """Cognito JWT 自動検証・認証マネージャー"""

    def __init__(self, app=None):
        self.enabled = os.environ.get("ENABLE_COGNITO_AUTH", "").lower() == "true"
        self.user_pool_id = os.environ.get("COGNITO_USER_POOL_ID", "").strip()
        self.client_id = os.environ.get("COGNITO_CLIENT_ID", "").strip()
        self.domain = os.environ.get("COGNITO_DOMAIN", "").strip()
        self.app_url = os.environ.get("APP_URL", "").strip()
        self.region = os.environ.get("AWS_REGION", "us-east-1").strip()

        # Cognito 認証が有効なのに PyJWT が存在しない場合は即座に fail-fast
        if self.enabled and (jwt is None or PyJWKClient is None):
            logger.critical("[FATAL] ENABLE_COGNITO_AUTH=true requires PyJWT and cryptography, but failed to import.")
            sys.exit(1)

        self.jwks_client = None
        if self.enabled and self.user_pool_id and PyJWKClient:
            jwks_url = f"https://cognito-idp.{self.region}.amazonaws.com/{self.user_pool_id}/.well-known/jwks.json"
            self.jwks_client = PyJWKClient(jwks_url, cache_jwk_set=True, lifespan=3600)
            logger.info(f"Initialized Cognito JWKS client for User Pool: {self.user_pool_id}")

        if app:
            self.init_app(app)

    def init_app(self, app):
        """Flask アプリケーションへ統合 (コンテキストプロセッサやフックの登録)"""
        app.extensions["cognito_auth"] = self

        @app.before_request
        def _attach_user():
            g.current_user = self.get_current_user()

    @property
    def login_url(self) -> str:
        """Cognito Managed Login の URL"""
        if self.domain and self.client_id and self.app_url:
            callback_url = f"{self.app_url.rstrip('/')}/oauth2/callback"
            return (
                f"https://{self.domain}/login?"
                f"client_id={self.client_id}&"
                f"response_type=code&"
                f"scope=email+openid+profile&"
                f"redirect_uri={urllib.parse.quote(callback_url)}"
            )
        return ""

    @property
    def logout_url(self) -> str:
        """Cognito ログアウト URL"""
        if self.domain and self.client_id and self.app_url:
            return (
                f"https://{self.domain}/logout?"
                f"client_id={self.client_id}&"
                f"logout_uri={urllib.parse.quote(self.app_url)}"
            )
        return ""

    @property
    def passkey_add_url(self) -> str:
        """Passkey 追加登録画面 URL"""
        if self.domain and self.client_id and self.app_url:
            return (
                f"https://{self.domain}/passkeys/add?"
                f"client_id={self.client_id}&"
                f"redirect_uri={urllib.parse.quote(self.app_url)}"
            )
        return ""

    def verify_token(self, token: str):
        """
        JWT トークンを暗号学的に厳格検証する。
        検証項目: RS256電子署名, 有効期限 (exp), 発行者 (iss), クライアントID (aud/client_id)
        """
        if not self.enabled:
            # 認証無効環境 (ローカル開発用モック)
            return {"sub": "dev-user-12345", "email": "dev@example.com", "email_verified": True}, None

        if not self.jwks_client or not jwt:
            return None, "JWKS client or PyJWT is not initialized"

        try:
            signing_key = self.jwks_client.get_signing_key_from_jwt(token)
            issuer = f"https://cognito-idp.{self.region}.amazonaws.com/{self.user_pool_id}"
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                issuer=issuer,
                options={"verify_aud": False, "verify_exp": True},
            )

            # client_id 検証
            if self.client_id:
                token_client_id = claims.get("client_id") or claims.get("aud")
                if token_client_id != self.client_id:
                    return None, f"Client ID mismatch (expected {self.client_id}, got {token_client_id})"

            return claims, None
        except Exception as e:
            return None, str(e)

    def get_current_user(self):
        """
        リクエスト内のヘッダー・Cookie からトークンを自動探索し、
        安全に検証された AuthenticatedUser オブジェクトを返す。
        未認証または改ざんトークンの場合は None を返す。
        """
        # リクエストコンテキスト外（CLI / テスト）の安全対策
        if not has_request_context():
            if not self.enabled:
                return AuthenticatedUser({"sub": "dev-user-12345", "email": "dev@example.com", "email_verified": True})
            return None

        # Flask g キャッシュがあればそれを返す
        if hasattr(g, "current_user") and g.current_user is not None:
            return g.current_user

        if not self.enabled:
            return AuthenticatedUser({"sub": "dev-user-12345", "email": "dev@example.com", "email_verified": True})

        # 1. Authorization: Bearer <jwt>
        token = ""
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:].strip()

        # 2. Flask session (id_token)
        from flask import session
        if not token and hasattr(session, "get") and session.get("id_token"):
            token = session.get("id_token", "").strip()

        # 3. Cookie: cognito_id_token
        if not token and "cognito_id_token" in request.cookies:
            token = request.cookies.get("cognito_id_token", "").strip()

        # 4. Cookie: cognito_access_token
        if not token and "cognito_access_token" in request.cookies:
            token = request.cookies.get("cognito_access_token", "").strip()

        # 5. ALB OIDC ヘッダー (x-amzn-oidc-data)
        if not token and "x-amzn-oidc-data" in request.headers:
            token = request.headers.get("x-amzn-oidc-data", "").strip()

        if not token:
            return None

        claims, err = self.verify_token(token)
        if err or not claims:
            logger.warning(f"[AUTH_FAILED] Token verification rejected: {err}")
            return None

        return AuthenticatedUser(claims)

    def render_unverified_email_error(self, email: str = "") -> Response:
        """email_verified: false に対する専用 403 HTML 画面"""
        html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>403 Forbidden - メール検証が必要です</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #0d1117; color: #c9d1d9; display: flex; align-items: center; justify-content: center; min-height: 100vh; margin: 0; }}
    .card {{ background: #161b22; border: 1px solid #30363d; border-radius: 8px; padding: 32px; max-width: 480px; width: 90%; text-align: center; box-shadow: 0 8px 24px rgba(0,0,0,0.5); }}
    h1 {{ color: #f85149; font-size: 24px; margin-top: 0; }}
    p {{ line-height: 1.6; color: #8b949e; }}
    .email {{ font-weight: bold; color: #58a6ff; }}
    .btn {{ display: inline-block; background: #238636; color: #ffffff; text-decoration: none; padding: 10px 20px; border-radius: 6px; font-weight: bold; margin-top: 20px; }}
    .btn:hover {{ background: #2ea043; }}
  </style>
</head>
<body>
  <div class="card">
    <h1>403 Forbidden</h1>
    <p>アカウント <span class="email">{email or 'お客様のメールアドレス'}</span> はまだメールアドレスの確認が完了していません。</p>
    <p>送信された確認メール内の認証コードまたはリンクを確認し、メール検証を完了してから再度アクセスしてください。</p>
    <a href="{self.login_url or '/'}" class="btn">ログイン画面へ戻る</a>
  </div>
</body>
</html>"""
        return Response(html, status=403, mimetype="text/html")


# グローバルシングルトンインスタンス
cognito_auth = CognitoAuth()


def get_current_user():
    """現在の認証済みユーザーを取得するグローバルヘルパー関数"""
    return cognito_auth.get_current_user()


def require_auth(view_func):
    """
    エンドポイントを保護するデコレータ。
    未認証時は Cognito ログイン画面へ 302 リダイレクト、
    メール未検証なら 403 Forbidden エラー画面を返却。
    認証済みの場合は view_func(user, ...) に user オブジェクトを渡すか、
    引数を受け取らない view_func() もそのまま透過実行可能。
    """
    @wraps(view_func)
    def decorated(*args, **kwargs):
        user = get_current_user()
        if not user:
            # API リクエストの場合は 401 JSON、ブラウザアクセスの場合は 302 リダイレクト
            if request.path.startswith("/api/") or request.headers.get("Accept") == "application/json":
                return {"error": "unauthorized", "message": "Authentication required"}, 401
            login_url = cognito_auth.login_url
            if login_url:
                return redirect(login_url)
            return {"error": "unauthorized", "message": "Authentication required"}, 401

        # email_verified: false の防御
        if not user.email_verified:
            logger.warning(f"[AUTH_REJECT_UNVERIFIED] email_verified is false for {user.email}")
            return cognito_auth.render_unverified_email_error(user.email)

        # view_func が user 引数を期待している場合は渡す
        import inspect
        sig = inspect.signature(view_func)
        if "user" in sig.parameters:
            kwargs["user"] = user

        return view_func(*args, **kwargs)

    return decorated
