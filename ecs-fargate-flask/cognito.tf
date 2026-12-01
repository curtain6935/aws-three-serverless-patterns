# ==============================================================================
# Amazon Cognito User Pool & Client (Passwordless: Passkey / FIDO2 + Email OTP)
# Managed Login v2 - Optional (controlled by var.enable_cognito)
# ==============================================================================

resource "aws_cognito_user_pool" "main" {
  count = var.enable_cognito ? 1 : 0
  name  = "${var.app_name}-user-pool"

  # メールアドレスでのサインイン
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]

  # 管理者によるユーザー登録のみ許可 (セルフサインアップ不許可)
  admin_create_user_config {
    allow_admin_create_user_only = true
  }

  # 1. パスキー (WebAuthn / FIDO2) 向け高度セキュリティ
  user_pool_add_ons {
    advanced_security_mode = "AUDIT"
  }

  # 2. サインインポリシー: パスキー (WebAuthn), メールOTP, パスワード (AWS API仕様上PASSWORD必須)
  sign_in_policy {
    allowed_first_auth_factors = [
      "PASSWORD",
      "WEB_AUTHN", # Passkey (Touch ID, Face ID, etc.)
      "EMAIL_OTP"  # メール送信のワンタイムパスコード
    ]
  }

  # パスワードポリシー
  password_policy {
    minimum_length    = 8
    require_lowercase = true
    require_numbers   = true
    require_symbols   = false
    require_uppercase = true
  }

  # 属性スキーマ
  schema {
    attribute_data_type = "String"
    name                = "email"
    required            = true
    mutable             = true
  }

  tags = {
    Name = "${var.app_name}-user-pool"
  }
}

# Cognito ユーザープールドメイン (Managed Login v2)
resource "aws_cognito_user_pool_domain" "main" {
  count                 = var.enable_cognito ? 1 : 0
  domain                = "${var.app_name}-auth-${data.aws_caller_identity.current.account_id}"
  user_pool_id          = aws_cognito_user_pool.main[0].id
  managed_login_version = 2
}

# Cognito User Pool Client
resource "aws_cognito_user_pool_client" "client" {
  count        = var.enable_cognito ? 1 : 0
  name         = "${var.app_name}-client"
  user_pool_id = aws_cognito_user_pool.main[0].id

  generate_secret = false # SPA / Web アプリ向け (PKCE 対応)

  # パスワードレス認証フローの許可
  explicit_auth_flows = [
    "ALLOW_USER_AUTH", # Passkey / Email OTP に必須
    "ALLOW_REFRESH_TOKEN_AUTH"
  ]

  # トークン有効期限設計 (ゼロトラスト & 利便性両立)
  access_token_validity  = 15
  id_token_validity      = 15
  refresh_token_validity = 1

  token_validity_units {
    access_token  = "minutes"
    id_token      = "minutes"
    refresh_token = "days"
  }

  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["email", "openid", "profile"]
  supported_identity_providers         = ["COGNITO"]

  callback_urls = [
    var.domain_name != "" ? "https://${var.domain_name}/oauth2/idpresponse" : "http://localhost:8080/oauth2/idpresponse",
    var.domain_name != "" ? "https://${var.domain_name}/oauth2/callback" : "http://localhost:8080/oauth2/callback",
    var.domain_name != "" ? "https://${var.domain_name}/" : "http://localhost:8080/"
  ]

  logout_urls = [
    var.domain_name != "" ? "https://${var.domain_name}/" : "http://localhost:8080/"
  ]
}

# ------------------------------------------------------------------------------
# Cognito Managed Login v2 ブランディング & パスキー自動設定
# ------------------------------------------------------------------------------
resource "terraform_data" "cognito_branding" {
  count = var.enable_cognito ? 1 : 0

  triggers_replace = [
    aws_cognito_user_pool.main[0].id,
    aws_cognito_user_pool_client.client[0].id,
    aws_cognito_user_pool_domain.main[0].managed_login_version
  ]

  provisioner "local-exec" {
    command = <<-EOT
      PROFILE_ARG=""
      if [ -n "${var.aws_profile}" ]; then
        PROFILE_ARG="--profile ${var.aws_profile}"
      fi

      echo "Configuring WebAuthn / Passkey relying party ID..."
      aws cognito-idp set-user-pool-mfa-config \
        --user-pool-id "${aws_cognito_user_pool.main[0].id}" \
        --web-authn-configuration "RelyingPartyId=${aws_cognito_user_pool_domain.main[0].domain}.auth.${var.aws_region}.amazoncognito.com,UserVerification=preferred" \
        --region "${var.aws_region}" \
        $PROFILE_ARG

      EXISTING=$(aws cognito-idp describe-managed-login-branding-by-client \
        --user-pool-id "${aws_cognito_user_pool.main[0].id}" \
        --client-id "${aws_cognito_user_pool_client.client[0].id}" \
        --region "${var.aws_region}" \
        $PROFILE_ARG 2>/dev/null || true)
      if [ -z "$EXISTING" ]; then
        echo "Creating default Cognito Managed Login branding..."
        aws cognito-idp create-managed-login-branding \
          --user-pool-id "${aws_cognito_user_pool.main[0].id}" \
          --client-id "${aws_cognito_user_pool_client.client[0].id}" \
          --use-cognito-provided-values \
          --region "${var.aws_region}" \
          $PROFILE_ARG
      fi
    EOT
  }

  depends_on = [
    aws_cognito_user_pool_domain.main,
    aws_cognito_user_pool_client.client
  ]
}
