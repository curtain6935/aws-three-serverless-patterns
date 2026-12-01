# Serverless Flask Zip Starter Kit (Pure Zip & Defense-in-Depth)

Docker コンテナや Amazon ECR を一切使わず、**純粋な Zip パッケージ型 AWS Lambda (Python 3.12 / Graviton arm64)** と **CloudFront（S3 向け OAC ＋ Function URL 向け `X-Origin-Verify` 検証）** を組み合わせた、月額維持費 $0（ゼロスケール）の究極に軽量な Web アプリケーションテンプレートです。

---

## 🌟 特徴

1. **Docker / ECR 完全不要**:
   - Python の `pip` と `zip` だけでビルド・デプロイが完結。コンテナイメージの管理や ECR 保管コストが一切発生しません。
2. **爆速コールドスタート (Sub-second)**:
   - コンテナイメージの展開処理がないため、初回起動レイテンシが数百ミリ秒レベルに短縮されます。
3. **多層防御 (Defense-in-Depth) & 偽装ヘッダー無毒化**:
   - `lambda_handler.py` による WSGI ブリッジレイヤーで、未検証の `X-Forwarded-*` / `X-Real-IP` 偽装ヘッダーを強制削除し、Lambda Payload v2 の `sourceIp` を真のクライアント IP として注入。
   - Amazon Cognito の公開鍵（JWKS）による JWT 電子署名（RS256）厳格検証、および未認証・偽装アクセスの即時遮断（401 / 302）。
4. **関心事の分離 (S3 静的バイパス)**:
   - 静的アセット（`/static/*`, `/robots.txt`, `/favicon.ico` 等）は CloudFront から直接 S3 へ配信され、Lambda は一切起動しません。
5. **ゼロトラスト Multi-CI/CD**:
   - **GitHub Actions**: AWS IAM OIDC キーレス認証。Secrets の保管数は **ゼロ**。
   - **Forgejo Actions**: AWS IAM Roles Anywhere X.509 PKI 認証。
   - **可観測性**: ビルド時に `build_info.json` を埋め込み、Web UI 上にデプロイ元バッジ（🐙 GitHub / 🦊 Forgejo / 💻 Local）、コミット ID、HTTP ヘッダー（`x-deployment-source`, `x-git-commit`）を出力。

---

## 📁 ディレクトリ構成

```text
.
├── Makefile                      # プロビジョニング、ビルド、CI/CD 設定、テスト自動化
├── provider.tf                   # OpenTofu / AWS プロバイダー設定
├── variables.tf                  # 設定変数定義
├── terraform.tfvars.example      # 変数設定サンプル
├── cloudfront.tf                 # CloudFront (X-Origin-Verify ➔ Lambda FURL, OAC ➔ S3)
├── lambda.tf                     # アプリケーション Lambda (Python 3.12, arm64, Zip 型)
├── s3_static.tf                  # S3 静的配信バケット
├── s3_reports.tf                 # 監査レポート & ログバケット (Glacier / 自動削除)
├── waf.tf                        # AWS WAF v2 (CloudFront スコープ)
├── cognito.tf                    # パスワードレス認証 User Pool (Passkey / Email OTP)
├── github_oidc.tf                # GitHub Actions OIDC ロール
├── roles_anywhere.tf             # Forgejo Actions Roles Anywhere 設定
├── app/
│   ├── app.py                    # Flask Web アプリケーション
│   ├── lambda_handler.py         # WSGI ブリッジ & 境界多層防御ハンドラー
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
**Pure Zip 型のため Docker や ECR の準備は一切不要です。**

### 1. 変数定義ファイルの準備

```bash
cp terraform.tfvars.example terraform.tfvars
# 必要に応じて domain_name や app_name、github_repo などを編集
vim terraform.tfvars
```

### 2. ACM 証明書の発行要求 & 先行インフラ作成

```bash
make pre-cname
```

### 3. 外部 DNS サービスへの CNAME レコード登録

```bash
make show-cname
# => 表示された ACM 検証用 CNAME および Web サイト用の CNAME を DNS 管理画面に登録します
```

### 4. 証明書検証完了の待機 & 本番エイリアス有効化

```bash
make post-cname
```

### 5. アプリケーションのデプロイ & 静的アセット同期

```bash
# Python コードの Zip 化 & Lambda デプロイ ＋ S3 静的アセット同期
make deploy-all

# (個別実行の場合: make deploy-lambda / make upload-static)
```

### 6. 動作検証 & 運用監視テスト

```bash
# Web・API・認証・WAF の結合スモークテスト
make test

# 運用監視・Slack 通知テスト (インシデント通知, Lambda タイムアウト検知, GuardDuty, Security Hub, 週次レポート)
make test-ops
```

### 7. クリーンアップ (リソース完全破棄)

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
   *(※ `AWS_REGION`、`LAMBDA_FUNCTION_NAME`、`STATIC_BUCKET_NAME`、`CLOUDFRONT_DIST_ID` は Forgejo リポジトリの Actions Variables に設定してください)*
