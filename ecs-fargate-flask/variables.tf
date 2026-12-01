# ==============================================================================
# Common Variables for Web Architecture Starter Kits
# ==============================================================================

variable "aws_region" {
  description = "AWS リージョン (CloudFront / Lambda / WAF / ACM の統一運用の観点から us-east-1 推奨)"
  type        = string
  default     = "us-east-1"
}

variable "aws_profile" {
  description = "AWS CLI プロファイル名 (空文字列の場合はデフォルト認証情報を使用)"
  type        = string
  default     = ""
}

variable "app_name" {
  description = "アプリケーション名および各種リソース名のプレフィックス"
  type        = string
  default     = "flask-web-app"
}

variable "environment" {
  description = "実行環境識別子 (production, staging, dev)"
  type        = string
  default     = "production"
}

variable "domain_name" {
  description = "カスタムドメイン名 (例: app.example.com / 空の場合は CloudFront のデフォルトドメインを使用)"
  type        = string
  default     = ""
}

variable "enable_custom_domain" {
  description = "カスタムドメインおよび CloudFront エイリアスを有効化するかどうか (pre-cname 時に false、CNAME 浸透後の post-cname 時に true)"
  type        = bool
  default     = false
}

# ------------------------------------------------------------------------------
# Cognito パスワードレス認証設定 (Passkey / WebAuthn + Email OTP)
# ------------------------------------------------------------------------------
variable "enable_cognito" {
  description = "Cognito パスワードレス認証基盤 (Passkey / FIDO2 + Email OTP + Managed Login v2) を有効化するかどうか"
  type        = bool
  default     = true
}

# ------------------------------------------------------------------------------
# セキュリティ & WAF 設定
# ------------------------------------------------------------------------------
variable "enable_waf" {
  description = "AWS WAF v2 を有効化するかどうか (Rate Limiting, IP Rep, Common Rules)"
  type        = bool
  default     = true
}

# ------------------------------------------------------------------------------
# Slack 通知 & レポーティング設定
# ------------------------------------------------------------------------------
variable "slack_webhook_url" {
  description = "Slack Incoming Webhook URL (空の場合は S3 デバッグ保存モード)"
  type        = string
  default     = ""
  sensitive   = true
}

variable "slack_debug_mode" {
  description = "Slack 送信デバッグモード (true の場合、S3 logs/notifications/ に Block Kit JSON を完全保存)"
  type        = bool
  default     = true
}

variable "usd_jpy_rate" {
  description = "Slack レポート用 USD/JPY 為替レート"
  type        = number
  default     = 160.0
}

# ------------------------------------------------------------------------------
# CI/CD 方式 1: GitHub Actions OIDC 設定
# ------------------------------------------------------------------------------
variable "github_repo" {
  description = "GitHub リポジトリ名 (owner/repo 形式 / 空の場合は OIDC ロール未作成)"
  type        = string
  default     = ""
}

variable "github_branch" {
  description = "GitHub Actions デプロイを許可するブランチ名"
  type        = string
  default     = "main"
}

# ------------------------------------------------------------------------------
# CI/CD 方式 2: Forgejo Actions / IAM Roles Anywhere 設定
# ------------------------------------------------------------------------------
variable "forgejo_repo" {
  description = "Forgejo リポジトリ名 (owner/repo 形式 / 空の場合は未連携)"
  type        = string
  default     = ""
}

variable "rolesanywhere_client_cn" {
  description = "IAM Roles Anywhere クライアント証明書の Common Name"
  type        = string
  default     = "forgejo-runner.example.com"
}

variable "rolesanywhere_ca_validity_days" {
  description = "エフェメラル使い捨て Root CA の有効日数"
  type        = number
  default     = 30
}

# ------------------------------------------------------------------------------
# ECS Fargate 固有設定
# ------------------------------------------------------------------------------
variable "fargate_cpu" {
  description = "Fargate タスクの CPU ユニット数 (256 = 0.25 vCPU)"
  type        = number
  default     = 256
}

variable "fargate_memory" {
  description = "Fargate タスクのメモリ量 (MB) (512 = 0.5 GB)"
  type        = number
  default     = 512
}

variable "desired_count" {
  description = "ECS サービスの常時起動タスク数"
  type        = number
  default     = 1
}
