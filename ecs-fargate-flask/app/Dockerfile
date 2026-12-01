# ==============================================================================
# Amazon ECS on AWS Fargate Container Image for Flask Web App
# Standard OCI Container without any Lambda dependencies (No cgroup freeze)
# ==============================================================================

FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080 \
    APP_HOME=/app

WORKDIR ${APP_HOME}

# 最小限のシステムツール
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# 依存パッケージのインストール
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# アプリケーションコードのコピー
COPY . .
RUN chmod -R a+rX ${APP_HOME}

# 非 root ユーザーで実行
USER nobody

EXPOSE 8080

# Gunicorn WSGI サーバーによる常時稼働 (freeze なし)
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "2", "--threads", "4", "--timeout", "30", "--access-logfile", "-", "app:app"]
