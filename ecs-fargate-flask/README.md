# Amazon ECS on AWS Fargate Flask Web Starter Kit (Always-on / No cgroup freeze)

Amazon ECS on AWS Fargate（常時稼働コンテナ）と Application Load Balancer (ALB)、CloudFront、AWS WAF v2、Amazon Cognito パスワードレス認証を組み合わせた、**非同期・バックグラウンド処理や常時接続に完全対応した Web アプリケーションテンプレート**です。

---

## 🌟 特徴

1. **常時稼働 & cgroup freeze の完全撤廃**:
   - AWS Lambda と異なり、HTTP レスポンス（200 OK）返却後もコンテナプロセスは**凍結（freeze）されません**。
   - バックグラウンドスレッド、非同期キュー処理（Celery 等）、WebSocket、長時間のデータ集計タスクが安全に動作し続けます。
2. **Lambda 固有コード・制約の完全排除**:
   - `lambda_handler.py` や Lambda Runtime Interface Client (RIC) 等の Lambda 特有の流儀は一切不要。
   - ローカルの Docker 環境で動作する標準的な Flask ＋ Gunicorn（`CMD ["gunicorn", ... "app:app"]`）がそのまま動きます。
3. **ゼロ NAT Gateway アーキテクチャ**:
   - Fargate タスクに Public IP を割り当てつつ、セキュリティグループで「ALB からのポート 8080 のみ許可」とすることで、直接の外部アクセスを遮断しながら、**月額約 $32 の NAT Gateway 費用を完全カット**しています。
4. **関心事の分離 (S3 静的バイパス & WAF 境界防御)**:
   - 静的アセット（`/static/*`, `/robots.txt`, `/favicon.ico` 等）は CloudFront から直接 S3 へ配信され、Fargate コンテナの負荷を消費しません。
   - ALB 前段に CloudFront を配置し、検証用カスタムヘッダー（`X-Origin-Verify`）により ALB への直叩きアクセスを 403 で遮断。
   - カスタムドメイン有効化後（`make post-cname`）は、CloudFront から `Host` ヘッダーを転送（`Managed-AllViewer`）して ALB 側にも同一ドメインの ACM 証明書を適用することで、**追加 CNAME なしで CloudFront ➔ ALB 間も自動で HTTPS (`https-only`) 化**します（`pre-cname` 時やカスタムドメイン未設定時は plain HTTP にフォールバック）。
5. **ゼロトラスト Multi-CI/CD**:
   - **GitHub Actions**: AWS IAM OIDC キーレス認証。Secrets の保管数は **ゼロ**（Variables のみ）。
   - **Forgejo Actions**: AWS IAM Roles Anywhere X.509 PKI 認証。
   - ECR への ARM64 コンテナプッシュ後、`aws ecs update-service --force-new-deployment` によりローリングアップデートを実行。

---

> [!NOTE]
> **【考察：ECS Fargate を「サーバレス」と呼んで本当にいいのか？】**
> AWS Fargate は「サーバレス・コンテナ」と呼ばれ、EC2 のように Linux Kernel のパッチ当てやホストマシンの面倒を見る必要はありません（NoOps）。
> しかし、**「リクエストがゼロでもコンテナが常時 1 つ以上稼働し続け、固定費（月額約 $15〜$40+）が発生する」** という点において、Lambda のような完全ゼロスケールとは本質的に異なります。
> 「完全に FaaS（月額 $0）でよいなら」、「常時起動・freeze 回避が必要なら本テンプレート」という明確な使い分けが重要です。

---

## 📁 ディレクトリ構成

```text
.
├── Makefile                      # プロビジョニング、ECR ビルド、CI/CD 設定
├── provider.tf                   # Terraform / AWS プロバイダー設定
├── variables.tf                  # 設定変数定義
├── terraform.tfvars.example      # 変数設定サンプル
├── backend.hcl.example           # S3 リモートバックエンド設定サンプル
├── network.tf                    # VPC, パブリックサブネット, IGW (No-NAT)
├── security_groups.tf            # ALB & ECS タスク用セキュリティグループ
├── alb.tf                        # Application Load Balancer & Target Group
├── acm.tf                        # ACM SSL/TLS 証明書 (DNS 検証)
├── cloudfront.tf                 # CloudFront (ALB ➔ 動的, S3 ➔ 静的 OAC)
├── ecs.tf                        # ECS クラスター, Fargate タスク定義, サービス
├── ecr.tf                        # Amazon ECR リポジトリ
├── s3_static.tf                  # S3 静的配信バケット
├── s3_reports.tf                 # 監査ログバケット
├── waf.tf                        # AWS WAF v2 (コアルールセット & IP レピュテーション)
├── cognito.tf                    # パスワードレス認証 User Pool (Passkey / Email OTP)
├── github_oidc.tf                # GitHub Actions OIDC ロール
├── roles_anywhere.tf             # Forgejo Actions Roles Anywhere 設定
├── outputs.tf                    # Terraform 出力値
├── app/
│   ├── app.py                    # Flask Web アプリ (常駐バックグラウンドスレッド内蔵)
│   ├── Dockerfile                # Python 3.12-slim 標準 Dockerfile (Lambda 依存なし)
│   ├── requirements.txt          # Python 依存関係
│   ├── templates/index.html      # UI テンプレート (Background Tasks 表示)
│   ├── static_assets/            # S3 直配信静的アセット
│   ├── .github/workflows/deploy.yml
│   └── .forgejo/workflows/deploy.yml
└── tests/
    └── run-tests.sh              # 自動スモークテストスイート
```

---

## 🚀 クイックスタート

本スターターキットは、外部 DNS サービスでの手動 CNAME 登録に標準対応した 2 段階プロビジョニングを採用しています。
**ECS Fargate 型のため、インフラ作成前に ECR リポジトリの準備と初期コンテナイメージのプッシュを行います。**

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
# コンテナイメージのビルド & ECS ローリングアップデート ＋ S3 静的アセット同期
make deploy-all

# (個別実行の場合: make deploy-app / make upload-static)
```

### 7. 動作検証 & 運用監視テスト

```bash
# Web・API・認証・WAF・バックグラウンドタスクの結合スモークテスト
make test

# 運用監視・Slack 通知テスト (インシデント通知, OOMKilled/CPU暴走自己治癒, GuardDuty, Security Hub, 週次レポート)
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
   *(※ `AWS_REGION`、`ECR_REPOSITORY`、`ECS_CLUSTER`、`ECS_SERVICE`、`STATIC_BUCKET_NAME`、`CLOUDFRONT_DIST_ID` は Forgejo リポジトリの Actions Variables に設定してください)*
