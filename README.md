# AWS Web Architecture Starter Kits (3 Patterns)

### Pure Zip Lambda / LWA Container Lambda / Amazon ECS on AWS Fargate

AWS 上でセキュアかつ本番運用可能な Web アプリケーションを構築・運用するための **3 つの実践的スターターキット（IaC: OpenTofu / Terraform）** です。

「どのアーキテクチャを選ぶべきか」という設計判断から、多層防御セキュリティ、Amazon Cognito パスワードレス認証、ゼロトラスト CI/CD、運用監視（Slack 通知・週次サマリー）まで、現場で求められるベストプラクティスを網羅しています。

---

## 🌟 3 つのアーキテクチャ類型と選定基準

| 比較項目                    | ① Pure Zip Lambda (`serverless-flask-zip`)    | ② LWA Container Lambda (`serverless-flask-lwa`) | ③ ECS on AWS Fargate (`ecs-fargate-flask`)    |
| :-------------------------- | :-------------------------------------------- | :---------------------------------------------- | :-------------------------------------------- |
| **実行基盤**                | **AWS Lambda** (Python 3.12 / Graviton arm64) | **AWS Lambda** + AWS Lambda Web Adapter         | **Amazon ECS on AWS Fargate** (Linux arm64)   |
| **サーバレス性**            | **真のサーバレス** (完全ゼロスケール)         | **真のサーバレス** (完全ゼロスケール)           | **マネージド・コンテナ** (常時起動)           |
| **課金形態**                | リクエスト時のみ (アイドル時 **$0.00**)       | リクエスト時のみ (アイドル時 **$0.00**)         | 常時稼働 (タスク・ALB 毎分課金)               |
| **cgroup freeze**           | **あり** (レスポンス返却後に即座に凍結)       | **あり** (レスポンス返却後に即座に凍結)         | **なし** (バックグラウンドで処理が継続)       |
| **バックグラウンドタスク**  | 不可 (別スレッド等も凍結される)               | 不可 (別スレッド等も凍結される)                 | **完全対応** (Celery, スレッド, 常駐ループ)   |
| **WebSocket / 長時間通信**  | 最大 15 分まで (HTTP リクエスト毎)            | 最大 15 分まで (HTTP リクエスト毎)              | **完全対応** (双方向常時接続が可能)           |
| **コンテナ・Dockerfile**    | **完全不要** (`pip` と `zip` のみ)            | **普通の Dockerfile** (1行アダプター追加)       | **普通の Dockerfile** (`gunicorn app:app`)    |
| **開発体験**                | 通常の Flask だが WSGI ラッパー経由           | **ローカル Docker とほぼ同一**                  | **ローカル Docker と 100% 同一**              |
| **コールドスタート**        | **約 200ms 〜 400ms** (爆速)                  | **約 800ms 〜 1,200ms** (コンテナ初期化)        | **0ms** (常時起動のためゼロ)                  |
| **ALB の有無**              | **不要** (CloudFront ➔ Function URL)          | **不要** (CloudFront ➔ Function URL)            | **必須** (CloudFront ➔ ALB ➔ ECS)             |
| **月額維持費 (アクセス 0)** | **完全 $0.00 / 月**                           | **完全 $0.00 / 月**                             | **月額 約$15〜$25+** (ALB + Fargate 最小構成) |

### 💡 どのように選ぶべきか？

- **パターン ① [Pure Zip Lambda](serverless-flask-zip/) を選ぶべきケース**:
  - 月額費用を完全 $0 に抑えたい。
  - Docker やコンテナレジストリ（ECR）の運用管理を避け、Python の `pip` と `zip` だけでシンプルに完結させたい。
  - コールドスタートを極限まで短縮したい（管理画面、社内ツール、静的サイト＋API 等）。

- **パターン ② [LWA Container Lambda](serverless-flask-lwa/) を選ぶべきケース**:
  - 月額費用は $0（ゼロスケール）に保ちたいが、開発環境はローカルの Dockerfile で統一したい。
  - OS レベルの C 拡張モジュール、画像処理系、ヘッドレスブラウザ等のシステム依存パッケージをコンテナに同梱したい。
  - Lambda 固有のコード（ハンドラー関数等）を一切書かずに、普通の Flask / FastAPI アプリをそのまま動かしたい。

- **パターン ③ [ECS on AWS Fargate](ecs-fargate-flask/) を選ぶべきケース**:
  - HTTP レスポンスを返却した後も、バックグラウンドスレッドや非同期ワーカー（Celery 等）を動かし続けたい（Lambda の `cgroup freeze` が致命的になるワークロード）。
  - WebSocket による双方向常時通信や、15 分を超える長時間バッチ・データ処理を実行したい。
  - 一定以上の定常トラフィックがあり、コールドスタートをゼロにしたい。

### 📊 追加運用機能の比較

| 追加機能             | ① Pure Zip Lambda (`serverless-flask-zip`)    | ② LWA Container Lambda (`serverless-flask-lwa`) | ③ ECS on AWS Fargate (`ecs-fargate-flask`)     |
| :------------------- | :-------------------------------------------- | :---------------------------------------------- | :--------------------------------------------- |
| **Cognito JWT 検証** | `lambda_handler` で検証 ➔ リクエストヘッダー化 | ヘルパークラス添付 (`cognito_auth.py`)          | ヘルパークラス添付 (`cognito_auth.py`)         |
| **常時監視・通知**   | アプリエラー、Lambda タイムアウト検知         | アプリエラー、Lambda タイムアウト検知           | アプリエラー、コンテナ CPU 暴走・OOMKilled     |
| **週次サマリー**     | リクエスト数、Lambda 実行時間統計 (平均等)    | リクエスト数、Lambda 実行時間統計 (平均等)      | リクエスト数、ALB レスポンス時間、推定コスト   |
| **CI/CD デプロイ**   | Zip アーカイブ (`app.zip` / `build/app.zip`)  | ECR コンテナイメージ                            | ECR コンテナイメージ                           |

---

## 🛡️ 全テンプレート共通のアーキテクチャ & ベストプラクティス

すべてのテンプレートに以下の本番運用機能・セキュリティ設計が組み込まれています。

```
                  [ クライアント (Browser / API) ]
                                 │
                                 ▼
                     [ AWS WAF v2 (境界防御) ]
                                 │
                                 ▼
                 [ Amazon CloudFront (エッジキャッシュ) ]
                    │                           │
  (静的アセット: /static/*, etc.)          (動的リクエスト: /api/*, /)
                    │                           │
                    ▼                           ▼
            [ Amazon S3 ]               [ バックエンド ]
          (静的直返却: $0)              ├─ ① Pure Zip (Function URL)
                                        ├─ ② LWA (Function URL)
                                        └─ ③ ECS Fargate (ALB)
```

### 1. 関心事の分離 (S3 静的バイパス)

- `/static/*`、`/robots.txt`、`/favicon.ico`、`/.well-known/*` などの静的リクエストは CloudFront から直接 Amazon S3 へ配信。
- バックエンド（Lambda や Fargate）を一切起動・消費しないため、実行コストとレイテンシを最小化できます。

### 2. 境界防御 & 多層防御 (Defense-in-Depth)

- **AWS WAF v2**: レートリミット（DDoS 対策）、AWS 共通ルールセット、Bad-Bot 対策を標準適用。
- **オリジン直接アクセスの遮断**:
  - S3 静的オリジン: CloudFront **Origin Access Control (OAC)** により、S3 バケットへの直接アクセスを完全遮断。
  - Lambda パターン: CloudFront ➔ Lambda Function URL 間に検証用カスタムヘッダー（`X-Origin-Verify`）を付与し、直接アクセスを 403 遮断（※ CloudFront OAC の `AWS_IAM` 認可は POST/PUT 時にクライアント側での `x-amz-content-sha256` ヘッダー付与が必須となるため、通常の HTML フォームや POST API をそのまま動作させる目的でカスタムヘッダー検証を採用）。
  - ECS パターン: CloudFront ➔ ALB 間に検証用カスタムヘッダー（`X-Origin-Verify`）を付与し、ALB への直接 HTTP/HTTPS アクセスを 403 遮断。
- **No-NAT Gateway 設計 (ECS Fargate)**:
  - Fargate タスクに Public IP を割り当てつつ、セキュリティグループを「ALB からのポート 8080 のみ許可」に限定。
  - 外部からの直接通信を遮断しながら、月額約 $32 の NAT Gateway 費用を全廃。

### 3. Amazon Cognito パスワードレス認証

- Passkey (WebAuthn) および Email OTP による安全な認証を標準統合。
- **厳格な JWT 検証**: バックエンド側で JWKS 公開鍵による RS256 署名検証、有効期限（`exp`）、発行者（`iss`）、クライアント ID（`aud`）を検証。
- **未検証メールの遮断**: サインアップ直後の未検証ユーザー（`email_verified: false`）は 403 専用画面で確実に遮断。
- **ゲストアクセス切り替え**: Terraform 変数 `enable_cognito = false` に設定することで、認証なしの一般公開 Web サイトとしても即座に利用可能。

### 4. ゼロトラスト Multi-CI/CD

- **GitHub Actions**: AWS IAM OIDC フェデレーションによるキーレス認証。リポジトリに AWS アクセスキー（`AKIA...`）を保存する必要がなく、Secrets なし（Variables のみ）で安全にデプロイ。
- **Forgejo Actions**: AWS IAM Roles Anywhere X.509 PKI 認証に対応。社内閉域網やオンプレミス Runner から AWS への安全なデプロイパイプラインを提供。
- **トレーサビリティ**: ビルド時に `build_info.json` を埋め込み、Web 画面上にデプロイ元バッジ（🐙 GitHub / 🦊 Forgejo / 💻 Local）やコミットハッシュ、HTTP ヘッダー（`x-deployment-source`, `x-git-commit`）を出力。

### 5. 運用監視 & 自動自己治癒 (Observability & Self-Healing)

- **インシデント Slack 通知**:
  - Lambda: CloudWatch Logs サブスクリプションにより、タイムアウト（Task timed out）を検知して Slack 通知。
  - ECS: コンテナ OOMKilled（Exit Code 137）の即時発報、および CPU 暴走アラーム検知時の自動タスクローテーション（自己治癒）。
- **セキュリティ脅威連携**: GuardDuty および Security Hub の Medium 以上の脅威・逸脱イベントを EventBridge 経由で Slack へ即時ルーティング。
- **週次運用レポート**: 週次 cron で CloudWatch メトリクス（トラフィック数、WAF ブロック率、S3 静的バイパス率、Lambda 動作時間統計、推定 AWS コスト）を集計し、Slack へ自動サマリー投稿。

---

## 📁 リポジトリ構成

```text
.
├── README.md                      # 本ドキュメント
├── .gitignore
├── serverless-flask-zip/          # パターン①: Pure Zip 型 Lambda
│   ├── Makefile                   # ビルド・デプロイ・テスト用 Makefile
│   ├── README.md                  # パターン① 詳細ガイド
│   ├── app/                       # Flask アプリケーション (WSGI ラッパー)
│   ├── lambda/                    # 運用補助 Lambda (インシデント通知, 週次サマリー)
│   ├── tests/                     # 結合テストスクリプト
│   └── *.tf                       # OpenTofu / Terraform 定義
│
├── serverless-flask-lwa/          # パターン②: LWA コンテナ型 Lambda
│   ├── Makefile                   # Docker ビルド・ECR プッシュ・デプロイ
│   ├── README.md                  # パターン② 詳細ガイド
│   ├── app/                       # Flask アプリケーション (Dockerfile + LWA)
│   ├── lambda/                    # 運用補助 Lambda
│   ├── tests/                     # 結合テストスクリプト
│   └── *.tf                       # OpenTofu / Terraform 定義
│
└── ecs-fargate-flask/             # パターン③: Amazon ECS on AWS Fargate
    ├── Makefile                   # ビルド・ECS サービスローリングアップデート
    ├── README.md                  # パターン③ 詳細ガイド
    ├── app/                       # Flask アプリケーション (常駐スレッド対応)
    ├── lambda/                    # 運用補助 Lambda
    ├── tests/                     # 結合テストスクリプト
    └── *.tf                       # VPC, ALB, ECS, WAF, CloudFront 定義
```

---

## 🚀 クイックスタート

目的のアーキテクチャのディレクトリに移動し、セットアップを実行します。

### 前提条件

- AWS CLI v2 がインストールされ、適切な権限を持つプロファイル（または環境変数）が設定されていること。
- [OpenTofu](https://opentofu.org/)（または Terraform v1.5+）がインストールされていること。
- 独自ドメイン（お名前.com、Value Domain、Cloudflare、Route 53 など任意の DNS サービスで CNAME を設定できること。**AWS Route 53 ホストゾーンの契約は不要**です）。

### デプロイ手順例 (Pure Zip の場合)

本スターターキットは、外部 DNS サービスでの手動 CNAME 登録に標準対応した 2 段階プロビジョニングを採用しています。

```bash
# 1. 目的のディレクトリへ移動
cd serverless-flask-zip

# 2. 変数定義ファイルを準備
cp terraform.tfvars.example terraform.tfvars

# 3. terraform.tfvars を編集（ドメイン名、アプリ名、リージョン等を設定）
vim terraform.tfvars

# 4. ACM 証明書の発行要求 & 先行インフラ作成
make pre-cname

# 5. DNS に登録すべき CNAME レコードを確認・お使いの DNS サービスに登録
make show-cname
# => 表示された ACM 検証用 CNAME および Web サイト用の CNAME を対象の DNS 画面に登録します

# 6. 証明書の検証完了を待機 & CloudFront カスタムドメインを有効化
make post-cname

# 7. アプリケーションコードの Zip 化と Lambda への反映
make deploy-lambda

# 8. S3 への静的アセットアップロード
make upload-static

# 9. 結合スモークテストの実行
make test

# 10. 運用監視・Slack 通知のテスト
make test-ops
```

> [!NOTE]
> 各パターンの詳細なデプロイ手順、コンテナのビルド方法、CI/CD の設定方法については、各ディレクトリ内の `README.md` を参照してください。

---

## 🧹 クリーンアップ (リソース破棄)

検証完了後、以下のコマンドでプロビジョニングされた全 AWS リソースを完全に破棄し、課金を $0.00 に戻すことができます。

```bash
make destroy
```

---

## 📄 ライセンス

本リポジトリのコードは [MIT License](LICENSE) のもとで公開されています。
商用・非商用問わず、自由にご活用・カスタマイズいただけます。
