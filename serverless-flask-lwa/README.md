# Serverless Flask LWA Starter Kit (AWS Lambda Web Adapter & Container)

AWS 公式の **AWS Lambda Web Adapter (LWA)** を活用し、ローカルや Docker で動作する標準的な Flask Web アプリケーションコードを一切変更することなく、そのまま **AWS Lambda (コンテナイメージ / Graviton arm64)** として実行できる、月額維持費 $0（ゼロスケール）のサーバレスコンテナテンプレートです。

---

## 🌟 特徴

1. **ポータビリティ & コード無変更**:
   - `Dockerfile` に Lambda Web Adapter (`/opt/extensions/lambda-adapter`) を 1 行追加するだけで、通常の Flask アプリ（Gunicorn / Werkzeug 等）がそのまま Lambda 上で動作します。
   - Lambda 特有のハンドラー関数（`event, context`）を書く必要がなく、FastAPI や Express、Next.js 等の他フレームワークへも容易に応用可能です。
2. **ローカルと本番の完全一致**:
   - ローカル開発環境では `flask run` や `docker run -p 8080:8080` でそのままテスト可能。
   - コンテナイメージ化により、OS レベルのネイティブライブラリ依存（C 拡張モジュール、ヘッドレスブラウザ、画像処理系など）も自由に同梱可能です。
3. **多層防御 (Defense-in-Depth) & 境界セキュリティ**:
   - CloudFront ➔ Lambda Function URL 間のカスタムヘッダー検証（`X-Origin-Verify`）による直接アクセス 403 遮断（※ POST ボディの `x-amz-content-sha256` 署名制約を回避し、標準の HTML フォームや POST API をそのまま動作させる設計。S3 静的オリジンには OAC を適用）。
   - AWS WAF v2 によるレートリミットおよび悪意あるリクエストの遮断。
   - Amazon Cognito パスワードレス認証（Passkey / Email OTP）との統合。
4. **関心事の分離 (S3 静的バイパス)**:
   - 静的アセット（`/static/*`, `/robots.txt`, `/favicon.ico` 等）は CloudFront から直接 S3 へ配信され、Lambda やコンテナは起動しません。
5. **ゼロトラスト Multi-CI/CD**:
   - **GitHub Actions**: AWS IAM OIDC キーレス認証。Secrets の保管数は **ゼロ**（Variables のみ）。
   - **Forgejo Actions**: AWS IAM Roles Anywhere X.509 PKI 認証。
   - **可観測性**: ビルド時に `build_info.json` をイメージ内に自動注入し、Web UI 上にデプロイ元バッジ（🐙 GitHub / 🦊 Forgejo / 💻 Local）、コミット ID、HTTP ヘッダー（`x-deployment-source`, `x-git-commit`）を出力。

---

## 📁 ディレクトリ構成

```text
.
├── Makefile                      # プロビジョニング、ECR ビルド & プッシュ、CI/CD 設定
├── provider.tf                   # OpenTofu / AWS プロバイダー設定
├── variables.tf                  # 設定変数定義
├── terraform.tfvars.example      # 変数設定サンプル
├── cloudfront.tf                 # CloudFront (X-Origin-Verify ➔ Lambda FURL, OAC ➔ S3)
├── ecr.tf                        # Amazon ECR リポジトリ設定 (ライフサイクルポリシー付)
├── lambda.tf                     # アプリケーション Lambda (Image パッケージ型, arm64)
├── s3_static.tf                  # S3 静的配信バケット
├── s3_reports.tf                 # 監査レポート & ログバケット (Glacier / 自動削除)
├── waf.tf                        # AWS WAF v2 (CloudFront スコープ)
├── cognito.tf                    # パスワードレス認証 User Pool (Passkey / Email OTP)
├── github_oidc.tf                # GitHub Actions OIDC ロール
├── roles_anywhere.tf             # Forgejo Actions Roles Anywhere 設定
├── app/
│   ├── app.py                    # 標準的な Flask Web アプリケーション
│   ├── Dockerfile                # AWS Lambda Web Adapter 組み込み Dockerfile
│   ├── requirements.txt          # Python 依存関係
│   ├── templates/index.html      # UI テンプレート
│   ├── static_assets/            # S3 直配信静的アセット
│   ├── .github/workflows/deploy.yml
│   └── .forgejo/workflows/deploy.yml
└── tests/
    └── run-tests.sh              # 自動スモークテストスイート
```

---

## 🚀 クイックスタート

本スターターキットは、外部 DNS サービスでの手動 CNAME 登録に標準対応した 2 段階プロビジョニングを採用しています。
**LWA コンテナ型のため、インフラ作成前に ECR リポジトリの準備と初期コンテナイメージのプッシュを行います。**

### 1. 変数定義ファイルの準備

```bash
cp terraform.tfvars.example terraform.tfvars
# 必要に応じて domain_name や app_name、github_repo などを編集
vim terraform.tfvars
```

### 2. ECR リポジトリの作成 & 初期コンテナのプッシュ

```bash
# ECR リポジトリの先行作成
make setup-ecr

# 初期コンテナイメージのビルド & ECR プッシュ (ARM64)
make docker-build
make docker-push
```

### 3. ACM 証明書の発行要求 & 先行インフラ作成

```bash
make pre-cname
```

### 4. 外部 DNS サービスへの CNAME レコード登録

```bash
make show-cname
# => 表示された ACM 検証用 CNAME および Web サイト用の CNAME を DNS 管理画面に登録します
```

### 5. 証明書検証完了の待機 & 本番エイリアス有効化

```bash
make post-cname
```

### 6. アプリケーションのデプロイ & 静的アセット同期

```bash
# コンテナイメージのビルド & Lambda 更新 ＋ S3 静的アセット同期
make deploy-all

# (個別実行の場合: make deploy-lambda / make upload-static)
```

### 7. 動作検証 & 運用監視テスト

```bash
# Web・API・認証・WAF の結合スモークテスト
make test

# 運用監視・Slack 通知テスト (インシデント通知, Lambda タイムアウト検知, GuardDuty, Security Hub, 週次レポート)
make test-ops
```

### 8. クリーンアップ (リソース完全破棄)

```bash
make destroy
```

---

## 🤖 CI/CD 自動化設定

本リポジトリは、GitHub Actions（パブリック / クラウド OIDC）および Forgejo Actions（プライベート / オンプレミス PKI）の両方に対応しています。

### A. GitHub Actions (IAM OIDC キーレス認証)

長期 IAM アクセスキー（`AKIA...`）は完全不要です。リポジトリの Variables（公開変数）のみで安全に動作します。

1. GitHub CLI でログイン:
   ```bash
   gh auth login
   ```
2. Terraform 出力値から Variables を一括自動登録:
   ```bash
   make setup-github-vars REPO="your-org/your-repo"
   ```
   *(※ Secrets の登録は不要です)*

### B. Forgejo Actions (IAM Roles Anywhere X.509 PKI 認証)

社内閉域網やオンプレミス Runner から AWS への安全なデプロイを、使い捨てプライベート PKI で実現します。

1. Forgejo Web UI で OAuth2 アプリケーション（Client ID）を作成:
   - リダイレクト URI: `http://127.0.0.1:8080`
   - **「機密クライアント (Confidential Client)」のチェックを必ず OFF** にする。
2. `tea` CLI で OAuth ログイン:
   ```bash
   tea login add --url https://your-forgejo.example.com --oauth --client-id <CLIENT_ID>
   ```
3. 証明書 Secrets を一括自動登録（および Variables の手動設定）:
   ```bash
   # IAM Roles Anywhere の ARN および X.509 クライアント証明書・秘密鍵を Secrets に登録
   make setup-forgejo-secrets TOKEN="your-forgejo-token" REPO="your-org/your-repo"
   ```
   *(※ `AWS_REGION`、`ECR_REPOSITORY`、`LAMBDA_FUNCTION_NAME`、`STATIC_BUCKET_NAME`、`CLOUDFRONT_DIST_ID` は Forgejo リポジトリの Actions Variables に設定してください)*

---

## 📜 ライセンス

MIT License
