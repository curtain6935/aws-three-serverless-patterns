# ==============================================================================
# Makefile: Amazon ECS on AWS Fargate Flask & S3 Static Multi-CI/CD
# ==============================================================================

TF := tofu

# プロファイルおよびリージョンの動的検出
PROFILE_RAW := $(shell $(TF) output -json aws_profile 2>/dev/null | jq -r 'select(. != null and . != "") // empty')
ifeq ($(PROFILE_RAW),)
  AWS_PROFILE ?= default
else
  AWS_PROFILE ?= $(PROFILE_RAW)
endif

REGION_RAW := $(shell $(TF) output -json aws_region 2>/dev/null | jq -r 'select(. != null and . != "") // empty')
ifeq ($(REGION_RAW),)
  AWS_REGION ?= us-east-1
else
  AWS_REGION ?= $(REGION_RAW)
endif

export AWS_PROFILE
export AWS_REGION

ECR_REPO_URL       = $(shell $(TF) output -json ecr_repository_url 2>/dev/null | jq -r 'select(. != null and . != "") // empty')
ECR_REGISTRY       = $(shell echo $(ECR_REPO_URL) | cut -d'/' -f1)
ECS_CLUSTER        = $(shell $(TF) output -json ecs_cluster_name 2>/dev/null | jq -r 'select(. != null and . != "") // empty')
ECS_SERVICE        = $(shell $(TF) output -json ecs_service_name 2>/dev/null | jq -r 'select(. != null and . != "") // empty')

LAMBDA_NAME        = $(shell $(TF) output -json lambda_function_name 2>/dev/null | jq -r 'select(. != null and . != "") // empty')
STATIC_BUCKET      = $(shell $(TF) output -json static_bucket_name 2>/dev/null | jq -r 'select(. != null and . != "") // empty')
REPORTS_BUCKET     = $(shell $(TF) output -json reports_bucket_name 2>/dev/null | jq -r 'select(. != null and . != "") // empty')
WEEKLY_LAMBDA      = $(shell $(TF) output -json weekly_reporter_function_name 2>/dev/null | jq -r 'select(. != null and . != "") // empty')
INCIDENT_LAMBDA    = $(shell $(TF) output -json incident_handler_function_name 2>/dev/null | jq -r 'select(. != null and . != "") // empty')
CANARY_LAMBDA      = $(shell $(TF) output -json lambda_canary_prober_name 2>/dev/null | jq -r 'select(. != null and . != "") // empty')
CLOUDFRONT_DIST_ID = $(shell $(TF) output -json cloudfront_distribution_id 2>/dev/null | jq -r 'select(. != null and . != "") // empty')
WEBSITE_URL        = $(shell $(TF) output -json website_url 2>/dev/null | jq -r 'select(. != null and . != "") // empty')
COGNITO_POOL_ID    = $(shell $(TF) output -json cognito_user_pool_id 2>/dev/null | jq -r 'select(. != null and . != "") // empty')
COGNITO_LOGIN_URL  = $(shell $(TF) output -json cognito_login_url 2>/dev/null | jq -r 'select(. != null and . != "") // empty')

.PHONY: help init pre-cname show-cname post-cname https-disable https-enable upload-static deploy-all test test-ops test-canary test-canary-alert test-incident test-guardduty test-securityhub test-weekly-report cat-notification logs-web destroy show-credentials setup-forgejo-secrets setup-github-vars login-url user-list create-user delete-user setup-ecr docker-build docker-push deploy-app test-oom logs-ecs

help:
	@echo "========================================================================"
	@echo "🚀 Amazon ECS on AWS Fargate Flask & S3 Static Multi-CI/CD"
	@echo "========================================================================"
	@echo "  make init                     : OpenTofu 初期化 (backend.hcl 適用)"
	@echo "  make setup-ecr                : [Step 1] ECR リポジトリのみ先行作成"
	@echo "  make docker-build             : Docker コンテナイメージをビルド (arm64)"
	@echo "  make docker-push              : ECR へログインしてイメージをプッシュ"
	@echo "  make deploy-app               : ECS サービスを強制再デプロイ (ローリングアップデート)"
	@echo "  make deploy-all               : コンテナビルド・プッシュ・ECS更新・静的ファイル同期を一括実行"
	@echo "  make pre-cname                : [Step 1] エイリアスなしでインフラ先行作成"
	@echo "  make show-cname               : [Step 2] DNS に登録すべき CNAME レコード表示"
	@echo "  make post-cname               : [Step 3] CNAME 浸透後にエイリアス有効化プロビジョニング"
	@echo "  make https-disable            : インフラを破壊・停止せず外部 HTTP/HTTPS アクセスをエッジで完全遮断 & コンテナ停止 (タスク数 0)"
	@echo "  make https-enable             : コンテナを再起動 (タスク数 1) & 外部 HTTP/HTTPS アクセスを再開"
	@echo "  make upload-static            : 静的アセット (robots.txt, favicon 等含む) を S3 へ同期 & CF パージ"
	@echo "  make test                     : 包括的受け入れ試験 (動的・静的バイパス・WAF) の実行"
	@echo "  make test-ops                 : 運用・監視・セキュリティ・死活監視テストを一括実行"
	@echo "  make test-canary              : /healthz と Cognito 画面の外形死活監視プローブを手動実行"
	@echo "  make test-canary-alert        : 擬似障害ペイロードによる Slack 赤色アラート & 緑色復旧通知の検証"
	@echo "  make test-incident            : インシデント通知 Lambda 疎通テスト"
	@echo "  make test-oom                 : ECS OOMKilled イベントのシミュレーションテスト"
	@echo "  make test-guardduty           : GuardDuty 脅威検知シミュレーションテスト"
	@echo "  make test-securityhub         : Security Hub 重大逸脱シミュレーションテスト"
	@echo "  make test-weekly-report       : 週間アクセス数付き週次サマリーレポート Lambda を手動実行"
	@echo "  make cat-notification        : S3 に保存された最新の Slack 通知ログ JSON を表示"
	@echo "  make login-url                : Cognito パスワードレス Managed Login URL を表示"
	@echo "  make user-list                : Cognito ユーザープール登録者一覧を表示"
	@echo "  make create-user EMAIL=...    : パスワードレス認証用ユーザーを作成"
	@echo "  make delete-user EMAIL=...    : Cognito ユーザーを削除"
	@echo "  make logs-ecs                 : ECS サービスの直近ログを表示"

	@echo "  make logs-web                 : Web (CloudFront) アクセスログを表示"
	@echo "  make show-credentials         : Forgejo Secrets 登録用の IAM Roles Anywhere 認証情報を表示"
	@echo "  make setup-forgejo-secrets TOKEN=xxx [REPO=user/repo] : Forgejo へ Actions Secrets を一括自動登録"
	@echo "  make setup-github-vars [REPO=owner/repo] : GitHub へ Actions Variables を gh CLI で一括自動登録"
	@echo "  make destroy                  : S3/ECR をクリーンアップし、全インフラを安全破棄 (課金 $$0 復帰)"
	@echo "========================================================================"

init:
	@if [ -f backend.hcl ]; then \
	  $(TF) init -backend-config=backend.hcl; \
	else \
	  $(TF) init; \
	fi

setup-ecr:
	@echo "===> [Step 1] ECR リポジトリのみ先行作成"..."
	$(TF) apply -target=aws_ecr_repository.app -target=aws_ecr_lifecycle_policy.app -auto-approve
	@echo "🎉 ECR リポジトリ作成完了: $(ECR_REPO_URL)"

# ------------------------------------------------------------------------------
# インフラ 2 段階プロビジョニング (カスタムドメイン ACM DNS 検証対応)
# ------------------------------------------------------------------------------
pre-cname:
	@echo "===> [Step 1] エイリアス無効化でインフラ先行作成中..."
	$(TF) apply -var="enable_custom_domain=false" -auto-approve
	@echo "🎉 先行インフラ作成完了。make show-cname で CNAME レコードを確認してください。"

show-cname:
	@echo "========================================================================"
	@echo "📋 DNS (Value Domain 等) に登録すべき CNAME レコード:"
	@echo "========================================================================"
	@echo "[1. ACM SSL/TLS 証明書 DNS 検証用 CNAME]"
	@$(TF) output -json cname_records_to_register 2>/dev/null | jq -r '.acm_validation[]? | "  ホスト名: \(.name)  -->  値 (宛先): \(.value)"'
	@echo ""
	@echo "[2. Web サイトルーティング用 CNAME]"
	@$(TF) output -json cname_records_to_register 2>/dev/null | jq -r 'select(.website_routing != null) | .website_routing | "  ホスト名: \(.name)  -->  値 (宛先): \(.value)"'
	@echo "========================================================================"

post-cname:
	@echo "===> [Step 3] カスタムドメインおよび CloudFront エイリアスを有効化中..."
	$(TF) apply -var="enable_custom_domain=true" -auto-approve
	@echo "🎉 カスタムドメインの有効化が完了しました！"

# ------------------------------------------------------------------------------
# 外部 HTTP/HTTPS アクセス制御 & ECS コンテナ停止・再開 (インフラ非破壊)
# エッジ (CloudFront) での遮断 + ECS Fargate タスク数ゼロによる CPU 課金停止
# ------------------------------------------------------------------------------
https-disable:
	@if [ -z "$(CLOUDFRONT_DIST_ID)" ]; then \
	  echo "❌ エラー: CLOUDFRONT_DIST_ID が取得できません。インフラ作成後に実行してください。"; exit 1; \
	fi
	@echo "===> CloudFront ($(CLOUDFRONT_DIST_ID)) を無効化 (HTTP/HTTPS 外部アクセス遮断) 中..."
	@tmp=$$(mktemp) && \
	aws cloudfront get-distribution-config --id $(CLOUDFRONT_DIST_ID) > $$tmp && \
	etag=$$(jq -r '.ETag' $$tmp) && \
	jq '.DistributionConfig | .Enabled = false' $$tmp > $${tmp}.cfg && \
	aws cloudfront update-distribution --id $(CLOUDFRONT_DIST_ID) --if-match "$$etag" --distribution-config file://$${tmp}.cfg >/dev/null && \
	rm -f $$tmp $${tmp}.cfg
	@echo "🔒 CloudFront ディストリビューションを無効化しました (外部 HTTP/HTTPS アクセス完全停止)。"
	@CANARY=$$($(TF) output -json canary_event_rule_name 2>/dev/null | jq -r 'select(. != null and . != "") // empty'); \
	if [ -n "$$CANARY" ] && aws events describe-rule --name "$$CANARY" >/dev/null 2>&1; then \
		echo "===> 外形死活監視 EventBridge ルール ($$CANARY) を一時停止中 (誤報アラート防止)..."; \
		aws events disable-rule --name "$$CANARY" && \
		echo "🐤 カナリア外形監視を一時停止しました。"; \
	fi
	@if [ -n "$(ECS_CLUSTER)" ] && [ -n "$(ECS_SERVICE)" ]; then \
		echo "===> ECS Fargate サービス ($(ECS_SERVICE)) のタスク数を 0 にスケーリング (CPU 課金完全停止)..."; \
		aws ecs update-service --cluster "$(ECS_CLUSTER)" --service "$(ECS_SERVICE)" --desired-count 0 --region $(AWS_REGION) >/dev/null && \
		echo "💤 ECS コンテナタスクを停止しました (タスク数: 0)。"; \
	fi
	@echo "※ リソースやデータは一切削除されず、再開時は 'make https-enable' を実行してください。"

https-enable:
	@if [ -z "$(CLOUDFRONT_DIST_ID)" ]; then \
	  echo "❌ エラー: CLOUDFRONT_DIST_ID が取得できません。インフラ作成後に実行してください。"; exit 1; \
	fi
	@if [ -n "$(ECS_CLUSTER)" ] && [ -n "$(ECS_SERVICE)" ]; then \
		echo "===> ECS Fargate サービス ($(ECS_SERVICE)) のタスク数を 1 に復帰中..."; \
		aws ecs update-service --cluster "$(ECS_CLUSTER)" --service "$(ECS_SERVICE)" --desired-count 1 --region $(AWS_REGION) >/dev/null && \
		echo "🚀 ECS コンテナタスクを起動しました (タスク数: 1)。"; \
	fi
	@echo "===> CloudFront ($(CLOUDFRONT_DIST_ID)) を有効化 (HTTP/HTTPS 外部アクセス再開) 中..."
	@tmp=$$(mktemp) && \
	aws cloudfront get-distribution-config --id $(CLOUDFRONT_DIST_ID) > $$tmp && \
	etag=$$(jq -r '.ETag' $$tmp) && \
	jq '.DistributionConfig | .Enabled = true' $$tmp > $${tmp}.cfg && \
	aws cloudfront update-distribution --id $(CLOUDFRONT_DIST_ID) --if-match "$$etag" --distribution-config file://$${tmp}.cfg >/dev/null && \
	rm -f $$tmp $${tmp}.cfg
	@echo "🚀 CloudFront ディストリビューションを有効化しました (外部 HTTP/HTTPS アクセス再開)。"
	@CANARY=$$($(TF) output -json canary_event_rule_name 2>/dev/null | jq -r 'select(. != null and . != "") // empty'); \
	if [ -n "$$CANARY" ] && aws events describe-rule --name "$$CANARY" >/dev/null 2>&1; then \
		echo "===> 外形死活監視 EventBridge ルール ($$CANARY) を再開中..."; \
		aws events enable-rule --name "$$CANARY" && \
		echo "🐤 カナリア外形監視を再開しました。"; \
	fi

# ------------------------------------------------------------------------------
# 静的アセット配信 & キャッシュパージ
# ------------------------------------------------------------------------------
upload-static:
	@if [ -z "$(STATIC_BUCKET)" ]; then \
	  echo "❌ エラー: STATIC_BUCKET が取得できません。インフラ作成後に実行してください。"; exit 1; \
	fi
	@echo "===> 静的アセットを S3 バケット ($(STATIC_BUCKET)) に同期中..."
	aws s3 sync app/static_assets/ s3://$(STATIC_BUCKET)/ --delete --region $(AWS_REGION)
	@if [ -n "$(CLOUDFRONT_DIST_ID)" ]; then \
	  echo "===> CloudFront キャッシュを無効化中 ($(CLOUDFRONT_DIST_ID))..."; \
	  aws cloudfront create-invalidation \
	    --distribution-id $(CLOUDFRONT_DIST_ID) \
	    --paths "/*" \
	    --region us-east-1 >/dev/null; \
	  echo "🎉 CloudFront キャッシュ無効化リクエスト発行完了"; \
	fi

# ------------------------------------------------------------------------------
# アプリケーションビルド & デプロイ (ECS Fargate Container)
# ------------------------------------------------------------------------------
docker-build:
	@if [ -z "$(ECR_REPO_URL)" ]; then \
	  echo "❌ エラー: ECR_REPO_URL が取得できません。make setup-ecr を先に実行してください。"; exit 1; \
	fi
	@echo "===> Docker コンテナイメージをビルド中 (arm64)..."
	@GIT_COMMIT=$$(git rev-parse --short HEAD 2>/dev/null || echo "unknown"); \
	GIT_BRANCH=$$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "unknown"); \
	BUILD_TIME=$$(date -u '+%Y-%m-%d %H:%M:%S UTC'); \
	python3 -c "import json; json.dump({'ci_platform':'Local Makefile','git_commit':'$$GIT_COMMIT','git_branch':'$$GIT_BRANCH','deployed_at':'$$BUILD_TIME','deploy_method':'Local Docker CLI (SSO)'}, open('app/build_info.json','w'))"
	if docker buildx version >/dev/null 2>&1; then \
	  docker buildx build --platform linux/arm64 -t $(ECR_REPO_URL):latest app/; \
	else \
	  docker build -t $(ECR_REPO_URL):latest app/; \
	fi
	@rm -f app/build_info.json
	@echo "🎉 Docker ビルド完了: $(ECR_REPO_URL):latest"

docker-push: docker-build
	@echo "===> ECR レジストリにログイン中..."
	@aws ecr get-login-password --region $(AWS_REGION) | docker login --username AWS --password-stdin $(ECR_REGISTRY) 2>/dev/null || true
	@echo "===> ECR へイメージをプッシュ中..."
	docker push $(ECR_REPO_URL):latest
	@echo "🎉 ECR プッシュ完了"

deploy-app: docker-push
	@if [ -z "$(ECS_CLUSTER)" ] || [ -z "$(ECS_SERVICE)" ]; then \
	  echo "❌ エラー: ECS_CLUSTER または ECS_SERVICE が取得できません。"; exit 1; \
	fi
	@echo "===> ECS サービスを強制再デプロイ: $(ECS_SERVICE)..."
	aws ecs update-service \
	  --cluster $(ECS_CLUSTER) \
	  --service $(ECS_SERVICE) \
	  --force-new-deployment \
	  --region $(AWS_REGION) >/dev/null
	@echo "  -> ECS タスクのローリングアップデート完了を待機中..."
	aws ecs wait services-stable \
	  --cluster $(ECS_CLUSTER) \
	  --services $(ECS_SERVICE) \
	  --region $(AWS_REGION)
	@echo "🎉 ECS サービスのローリングデプロイ完了"

deploy-all: deploy-app upload-static
	@echo "🚀 全コンポーネント (ECS コンテナ + 静的アセット) デプロイ完了"

# ------------------------------------------------------------------------------
# テスト & 運用監視
# ------------------------------------------------------------------------------
test:
	@echo "===> 包括的受け入れテストを実行..."
	@bash tests/run-tests.sh

test-incident:
	@if [ -z "$(INCIDENT_LAMBDA)" ]; then \
	  echo "❌ エラー: INCIDENT_LAMBDA が取得できません。"; exit 1; \
	fi
	@echo "===> インシデント通知 Lambda 疎通テストを実行..."
	aws lambda invoke \
	  --function-name $(INCIDENT_LAMBDA) \
	  --payload '{"action":"manual_test","type":"general"}' \
	  --cli-binary-format raw-in-base64-out \
	  --region $(AWS_REGION) \
	  /tmp/incident_response.json
	@cat /tmp/incident_response.json && echo ""
	@rm -f /tmp/incident_response.json
	@echo "🎉 インシデント通知テスト完了"

test-oom:
	@if [ -z "$(INCIDENT_LAMBDA)" ]; then \
	  echo "❌ エラー: INCIDENT_LAMBDA が取得できません。"; exit 1; \
	fi
	@echo "===> ECS OOMKilled イベントのシミュレーションテストを実行..."
	aws lambda invoke \
	  --function-name $(INCIDENT_LAMBDA) \
	  --payload '{"action":"manual_test","type":"oom"}' \
	  --cli-binary-format raw-in-base64-out \
	  --region $(AWS_REGION) \
	  /tmp/oom_response.json
	@cat /tmp/oom_response.json && echo ""
	@rm -f /tmp/oom_response.json
	@echo "🎉 OOMKilled シミュレーションテスト完了"

test-guardduty:
	@if [ -z "$(INCIDENT_LAMBDA)" ]; then \
	  echo "❌ エラー: INCIDENT_LAMBDA が取得できません。"; exit 1; \
	fi
	@echo "===> GuardDuty 脅威検知のシミュレーションテストを実行..."
	aws lambda invoke \
	  --function-name $(INCIDENT_LAMBDA) \
	  --payload '{"action":"manual_test","type":"guardduty"}' \
	  --cli-binary-format raw-in-base64-out \
	  --region $(AWS_REGION) \
	  /tmp/gd_response.json
	@cat /tmp/gd_response.json && echo ""
	@rm -f /tmp/gd_response.json
	@echo "🎉 GuardDuty シミュレーションテスト完了"

test-securityhub:
	@if [ -z "$(INCIDENT_LAMBDA)" ]; then \
	  echo "❌ エラー: INCIDENT_LAMBDA が取得できません。"; exit 1; \
	fi
	@echo "===> Security Hub 重大逸脱のシミュレーションテストを実行..."
	aws lambda invoke \
	  --function-name $(INCIDENT_LAMBDA) \
	  --payload '{"action":"manual_test","type":"securityhub"}' \
	  --cli-binary-format raw-in-base64-out \
	  --region $(AWS_REGION) \
	  /tmp/sh_response.json
	@cat /tmp/sh_response.json && echo ""
	@rm -f /tmp/sh_response.json
	@echo "🎉 Security Hub シミュレーションテスト完了"

test-weekly-report:
	@if [ -z "$(WEEKLY_LAMBDA)" ]; then \
	  echo "❌ エラー: WEEKLY_LAMBDA が取得できません。"; exit 1; \
	fi
	@echo "===> 週次サマリーレポート Lambda を手動実行..."
	aws lambda invoke \
	  --function-name $(WEEKLY_LAMBDA) \
	  --payload '{"action":"manual_test"}' \
	  --cli-binary-format raw-in-base64-out \
	  --region $(AWS_REGION) \
	  /tmp/weekly_response.json
	@cat /tmp/weekly_response.json && echo ""
	@rm -f /tmp/weekly_response.json
	@echo "🎉 週次サマリーレポート実行完了"

test-canary:
	@CANARY=$$(tofu output -raw lambda_canary_prober_name 2>/dev/null || echo "$(APP_NAME)-canary-prober"); \
	echo "===> [外形死活監視] canary_prober Lambda ($$CANARY) を実行中 (/healthz と Cognito ログイン画面をプローブ)..."; \
	aws lambda invoke \
	  --function-name "$$CANARY" \
	  --payload '{"trigger": "manual_test"}' \
	  --cli-binary-format raw-in-base64-out \
	  --region $(AWS_REGION) \
	  /tmp/canary_response.json; \
	cat /tmp/canary_response.json && echo ""; \
	rm -f /tmp/canary_response.json
	@echo "✅ 外形死活プローブが完了しました (正常時はサイレント、異常時または復旧時にのみ Slack 通知)。"

test-canary-alert:
	@CANARY=$$(tofu output -raw lambda_canary_prober_name 2>/dev/null || echo "$(APP_NAME)-canary-prober"); \
	echo "===> [外形死活監視障害テスト] 擬似障害ペイロードを送信して Slack 緊急アラートを検証中..."; \
	aws lambda invoke \
	  --function-name "$$CANARY" \
	  --payload '{"trigger": "test_alert", "simulate_failure": true}' \
	  --cli-binary-format raw-in-base64-out \
	  --region $(AWS_REGION) \
	  /tmp/canary_alert_response.json; \
	cat /tmp/canary_alert_response.json && echo ""; \
	rm -f /tmp/canary_alert_response.json; \
	echo ""; \
	echo "🚨 Slack に赤色のアラート通知が届いているか確認してください。"; \
	echo "===> 続いて正常プローブを実行し、緑色の復旧通知 (Recovery) が Slack に届くことを確認します..."; \
	sleep 2; \
	aws lambda invoke \
	  --function-name "$$CANARY" \
	  --payload '{"trigger": "recovery_test"}' \
	  --cli-binary-format raw-in-base64-out \
	  --region $(AWS_REGION) \
	  /tmp/canary_recovery_response.json >/dev/null 2>&1; \
	rm -f /tmp/canary_recovery_response.json; \
	echo "✅ Slack に緑色の復旧通知が届いたか確認してください。"

test-ops: test-canary test-incident test-oom test-guardduty test-securityhub test-weekly-report
	@echo "========================================================================"
	@echo "🎉 全運用・セキュリティ・監視疎通テスト完了"
	@echo "========================================================================"

cat-notification:
	@if [ -z "$(REPORTS_BUCKET)" ]; then \
	  echo "❌ エラー: REPORTS_BUCKET が取得できません。"; exit 1; \
	fi
	@echo "===> S3 バケット ($(REPORTS_BUCKET)) の最新通知ログを探索中..."
	@LATEST_KEY=$$(aws s3api list-objects-v2 \
	  --bucket $(REPORTS_BUCKET) \
	  --prefix "logs/notifications/" \
	  --region $(AWS_REGION) \
	  --query "reverse(sort_by(Contents, &LastModified))[0].Key" \
	  --output text 2>/dev/null); \
	if [ "$$LATEST_KEY" = "None" ] || [ -z "$$LATEST_KEY" ]; then \
	  echo "⚠️ 通知ログが見つかりませんでした。"; exit 0; \
	fi; \
	echo "📄 最新通知ログ: $$LATEST_KEY"; \
	echo "------------------------------------------------------------------------"; \
	aws s3 cp "s3://$(REPORTS_BUCKET)/$$LATEST_KEY" - --region $(AWS_REGION) | jq .; \
	echo "------------------------------------------------------------------------"

# ------------------------------------------------------------------------------
# ログ確認
# ------------------------------------------------------------------------------
logs-ecs:
	@if [ -z "$(ECS_SERVICE)" ]; then \
	  echo "❌ エラー: ECS_SERVICE が取得できません。"; exit 1; \
	fi
	@aws logs tail /ecs/$(ECS_SERVICE) --follow --region $(AWS_REGION)

logs-web:
	@if [ -z "$(REPORTS_BUCKET)" ]; then \
	  echo "❌ エラー: REPORTS_BUCKET が取得できません。"; exit 1; \
	fi
	@echo "===> S3 に保存された CloudFront アクセスログの最新 5 件を表示..."
	@aws s3 ls s3://$(REPORTS_BUCKET)/logs/cloudfront/ --region $(AWS_REGION) | sort -k1,2 -r | head -n 5

# ------------------------------------------------------------------------------
# Cognito ユーザー管理 & パスワードレス認証
# ------------------------------------------------------------------------------
login-url:
	@if [ -z "$(COGNITO_LOGIN_URL)" ]; then \
	  echo "⚠️ Cognito 認証は無効化されているか、URL が未設定です。"; exit 1; \
	fi
	@echo "========================================================================"
	@echo "🔐 Cognito Managed Login (パスワードレス) URL:"
	@echo "========================================================================"
	@echo "$(COGNITO_LOGIN_URL)"
	@echo "========================================================================"

user-list:
	@if [ -z "$(COGNITO_POOL_ID)" ]; then \
	  echo "❌ エラー: COGNITO_POOL_ID が取得できません。"; exit 1; \
	fi
	@echo "===> Cognito User Pool ($(COGNITO_POOL_ID)) ユーザー一覧:"
	@aws cognito-idp list-users \
	  --user-pool-id $(COGNITO_POOL_ID) \
	  --region $(AWS_REGION) \
	  --query "Users[*].{Username:Username,Status:UserStatus,Enabled:Enabled,Email:Attributes[?Name=='email'].Value|[0],Created:UserCreateDate}" \
	  --output table

create-user:
	@if [ -z "$(COGNITO_POOL_ID)" ]; then \
	  echo "❌ エラー: COGNITO_POOL_ID が取得できません。"; exit 1; \
	fi
	@if [ -z "$(EMAIL)" ]; then \
	  echo "❌ エラー: EMAIL を指定してください (例: make create-user EMAIL=user@example.com)"; exit 1; \
	fi
	@echo "===> パスワードレス認証用ユーザー作成: $(EMAIL)..."
	aws cognito-idp admin-create-user \
	  --user-pool-id $(COGNITO_POOL_ID) \
	  --username $(EMAIL) \
	  --user-attributes Name=email,Value=$(EMAIL) Name=email_verified,Value=true \
	  --message-action SUPPRESS \
	  --region $(AWS_REGION)
	@echo "🎉 ユーザー作成完了: $(EMAIL)"

delete-user:
	@if [ -z "$(COGNITO_POOL_ID)" ]; then \
	  echo "❌ エラー: COGNITO_POOL_ID が取得できません。"; exit 1; \
	fi
	@if [ -z "$(EMAIL)" ]; then \
	  echo "❌ エラー: EMAIL を指定してください (例: make delete-user EMAIL=user@example.com)"; exit 1; \
	fi
	@echo "===> ユーザー削除: $(EMAIL)..."
	aws cognito-idp admin-delete-user \
	  --user-pool-id $(COGNITO_POOL_ID) \
	  --username $(EMAIL) \
	  --region $(AWS_REGION)
	@echo "🎉 ユーザー削除完了: $(EMAIL)"

# ------------------------------------------------------------------------------
# CI/CD Credentials & Actions 自動登録
# ------------------------------------------------------------------------------
show-credentials:
	@echo "========================================================================"
	@echo "📋 Forgejo Secrets 登録用の IAM Roles Anywhere 認証情報"
	@echo "========================================================================"
	@echo "1. AWS_ROLES_ANYWHERE_ROLE_ARN:"
	@$(TF) output -raw roles_anywhere_role_arn 2>/dev/null || echo "未作成"
	@echo ""
	@echo "2. AWS_ROLES_ANYWHERE_PROFILE_ARN:"
	@$(TF) output -raw roles_anywhere_profile_arn 2>/dev/null || echo "未作成"
	@echo ""
	@echo "3. AWS_ROLES_ANYWHERE_TRUST_ANCHOR_ARN:"
	@$(TF) output -raw roles_anywhere_trust_anchor_arn 2>/dev/null || echo "未作成"
	@echo ""
	@echo "4. AWS_ROLES_ANYWHERE_CLIENT_CERT_PEM: (runner_credentials/client.crt)"
	@echo "5. AWS_ROLES_ANYWHERE_CLIENT_KEY_PEM:  (runner_credentials/client.key)"
	@echo "========================================================================"

setup-forgejo-secrets:
	@which tea >/dev/null 2>&1 || { echo "❌ エラー: tea CLI がインストールされていません。"; exit 1; }
	@if [ -z "$(TOKEN)" ]; then \
	  echo "❌ エラー: TOKEN を指定してください (例: make setup-forgejo-secrets TOKEN=your_token [REPO=owner/repo])"; exit 1; \
	fi
	@REPO_PATH="$(REPO)"; \
	if [ -z "$$REPO_PATH" ]; then \
	  REPO_PATH=$$($(TF) output -raw forgejo_repo 2>/dev/null || echo ""); \
	fi; \
	if [ -z "$$REPO_PATH" ]; then \
	  echo "❌ エラー: REPO が指定されておらず、terraform output からも取得できませんでした。"; exit 1; \
	fi; \
	echo "===> Forgejo Secrets をリポジトリ [$$REPO_PATH] に自動登録中..."; \
	ROLE_ARN=$$($(TF) output -raw roles_anywhere_role_arn 2>/dev/null || echo ""); \
	PROF_ARN=$$($(TF) output -raw roles_anywhere_profile_arn 2>/dev/null || echo ""); \
	TA_ARN=$$($(TF) output -raw roles_anywhere_trust_anchor_arn 2>/dev/null || echo ""); \
	tea secret create --repo "$$REPO_PATH" --name AWS_ROLES_ANYWHERE_ROLE_ARN --data "$$ROLE_ARN" --token $(TOKEN) >/dev/null 2>&1 && echo "  ✅ Secret [AWS_ROLES_ANYWHERE_ROLE_ARN] を登録しました"; \
	tea secret create --repo "$$REPO_PATH" --name AWS_ROLES_ANYWHERE_PROFILE_ARN --data "$$PROF_ARN" --token $(TOKEN) >/dev/null 2>&1 && echo "  ✅ Secret [AWS_ROLES_ANYWHERE_PROFILE_ARN] を登録しました"; \
	tea secret create --repo "$$REPO_PATH" --name AWS_ROLES_ANYWHERE_TRUST_ANCHOR_ARN --data "$$TA_ARN" --token $(TOKEN) >/dev/null 2>&1 && echo "  ✅ Secret [AWS_ROLES_ANYWHERE_TRUST_ANCHOR_ARN] を登録しました"; \
	if [ -f runner_credentials/client.crt ] && [ -f runner_credentials/client.key ]; then \
	  tea secret create --repo "$$REPO_PATH" --name AWS_ROLES_ANYWHERE_CLIENT_CERT_PEM --data "$$(cat runner_credentials/client.crt)" --token $(TOKEN) >/dev/null 2>&1 && echo "  ✅ Secret [AWS_ROLES_ANYWHERE_CLIENT_CERT_PEM] を登録しました"; \
	  tea secret create --repo "$$REPO_PATH" --name AWS_ROLES_ANYWHERE_CLIENT_KEY_PEM --data "$$(cat runner_credentials/client.key)" --token $(TOKEN) >/dev/null 2>&1 && echo "  ✅ Secret [AWS_ROLES_ANYWHERE_CLIENT_KEY_PEM] を登録しました"; \
	fi; \
	echo "🎉 Forgejo Secrets の登録が完了しました！"

setup-github-vars:
	@which gh >/dev/null 2>&1 || { echo "❌ エラー: gh CLI がインストールされていません。"; exit 1; }
	@REPO_PATH="$(REPO)"; \
	if [ -z "$$REPO_PATH" ]; then \
	  REPO_PATH=$$($(TF) output -raw github_repo 2>/dev/null || echo ""); \
	fi; \
	if [ -z "$$REPO_PATH" ]; then \
	  echo "❌ エラー: REPO が指定されておらず、terraform output からも取得できませんでした。"; exit 1; \
	fi; \
	echo "===> GitHub Actions Variables をリポジトリ [$$REPO_PATH] に自動登録中..."; \
	OIDC_ROLE=$$($(TF) output -raw github_oidc_role_arn 2>/dev/null || echo ""); \
	CF_ID=$$($(TF) output -raw cloudfront_distribution_id 2>/dev/null || echo ""); \
	STATIC_BUCKET=$$($(TF) output -raw static_bucket_name 2>/dev/null || echo ""); \
	REGION=$(AWS_REGION); \
	gh variable set AWS_OIDC_ROLE_ARN --body "$$OIDC_ROLE" -R "$$REPO_PATH" && echo "  ✅ Variable [AWS_OIDC_ROLE_ARN] を登録しました"; \
	gh variable set CLOUDFRONT_DIST_ID --body "$$CF_ID" -R "$$REPO_PATH" && echo "  ✅ Variable [CLOUDFRONT_DIST_ID] を登録しました"; \
	gh variable set STATIC_BUCKET_NAME --body "$$STATIC_BUCKET" -R "$$REPO_PATH" && echo "  ✅ Variable [STATIC_BUCKET_NAME] を登録しました"; \
	gh variable set AWS_REGION --body "$$REGION" -R "$$REPO_PATH" && echo "  ✅ Variable [AWS_REGION] を登録しました"; \
	echo "🎉 GitHub Actions Variables の登録が完了しました！"

# ------------------------------------------------------------------------------
# クリーンアップ & インフラ完全破棄
# ------------------------------------------------------------------------------
destroy:
	@echo "===> [クリーンアップ] ECR イメージを事前消去..."
	@if [ -n "$(ECR_REPO_URL)" ]; then \
	  REPO_NAME=$$(echo $(ECR_REPO_URL) | cut -d'/' -f2); \
	  IMAGES=$$(aws ecr list-images --repository-name $$REPO_NAME --region $(AWS_REGION) --query 'imageIds[*]' --output json 2>/dev/null || echo "[]"); \
	  if [ "$$IMAGES" != "[]" ] && [ -n "$$IMAGES" ]; then \
	    echo "ECR イメージ削除中: $$REPO_NAME"; \
	    aws ecr batch-delete-image --repository-name $$REPO_NAME --region $(AWS_REGION) --image-ids "$$IMAGES" >/dev/null 2>&1 || true; \
	  fi; \
	fi
	@echo "===> [クリーンアップ] S3 バケット内のオブジェクトを事前空化..."
	@if [ -n "$(STATIC_BUCKET)" ]; then \
	  aws s3 rm s3://$(STATIC_BUCKET) --recursive --region $(AWS_REGION) >/dev/null 2>&1 || true; \
	fi
	@if [ -n "$(REPORTS_BUCKET)" ]; then \
	  aws s3 rm s3://$(REPORTS_BUCKET) --recursive --region $(AWS_REGION) >/dev/null 2>&1 || true; \
	fi
	@echo "===> 全リソースの破棄を実行..."
	$(TF) destroy -auto-approve
	@echo "🎉 全リソースの破棄が完了しました (課金 $$0 復帰)。"
