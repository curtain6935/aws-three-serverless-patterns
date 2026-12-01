# ==============================================================================
# AWS IAM Roles Anywhere for Forgejo Actions (Private CI/CD)
# Ephemeral PKI (Root CA & Client Certificate) & Keyless IAM Role
# ==============================================================================

# 1. エフェメラル使い捨て Root CA (本環境専用に生成)
resource "tls_private_key" "ca" {
  algorithm = "RSA"
  rsa_bits  = 4096
}

resource "tls_self_signed_cert" "ca" {
  private_key_pem = tls_private_key.ca.private_key_pem

  subject {
    common_name  = "Flask Ephemeral CI/CD Root CA"
    organization = "Ephemeral CI/CD PKI"
  }

  validity_period_hours = var.rolesanywhere_ca_validity_days * 24
  is_ca_certificate     = true

  allowed_uses = [
    "cert_signing",
    "crl_signing",
    "digital_signature"
  ]
}

# 2. Forgejo Actions Runner 用クライアント証明書 & 秘密鍵
resource "tls_private_key" "client" {
  algorithm = "RSA"
  rsa_bits  = 4096
}

resource "tls_cert_request" "client" {
  private_key_pem = tls_private_key.client.private_key_pem

  subject {
    common_name  = var.rolesanywhere_client_cn
    organization = "Ephemeral CI/CD PKI"
  }
}

resource "tls_locally_signed_cert" "client" {
  cert_request_pem   = tls_cert_request.client.cert_request_pem
  ca_private_key_pem = tls_private_key.ca.private_key_pem
  ca_cert_pem        = tls_self_signed_cert.ca.cert_pem

  validity_period_hours = var.rolesanywhere_ca_validity_days * 24

  allowed_uses = [
    "client_auth",
    "digital_signature",
    "key_encipherment"
  ]
}

# 3. AWS IAM Roles Anywhere Trust Anchor
resource "aws_rolesanywhere_trust_anchor" "main" {
  name    = "${var.app_name}-trust-anchor"
  enabled = true

  source {
    source_data {
      x509_certificate_data = tls_self_signed_cert.ca.cert_pem
    }
    source_type = "CERTIFICATE_BUNDLE"
  }

  tags = {
    Name = "${var.app_name}-trust-anchor"
  }
}

# 4. AWS IAM Roles Anywhere Profile
resource "aws_rolesanywhere_profile" "main" {
  name             = "${var.app_name}-profile"
  enabled          = true
  duration_seconds = 3600

  role_arns = [
    aws_iam_role.roles_anywhere.arn
  ]

  tags = {
    Name = "${var.app_name}-profile"
  }
}

# 5. Roles Anywhere 認証用 IAM ロール
resource "aws_iam_role" "roles_anywhere" {
  name = "${var.app_name}-roles-anywhere-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Principal = {
          Service = "rolesanywhere.amazonaws.com"
        }
        Action = [
          "sts:AssumeRole",
          "sts:TagSession",
          "sts:SetSourceIdentity"
        ]
        Condition = {
          ArnEquals = {
            "aws:SourceArn" = aws_rolesanywhere_trust_anchor.main.arn
          }
        }
      }
    ]
  })

  tags = {
    Name = "${var.app_name}-roles-anywhere-role"
  }
}

# 6. Roles Anywhere 用最小権限ポリシー
resource "aws_iam_role_policy" "roles_anywhere" {
  name = "${var.app_name}-roles-anywhere-policy"
  role = aws_iam_role.roles_anywhere.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      # ECR 操作権限 (Docker Build & Push)
      {
        Effect = "Allow"
        Action = [
          "ecr:GetAuthorizationToken"
        ]
        Resource = "*"
      },
      {
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability",
          "ecr:GetDownloadUrlForLayer",
          "ecr:BatchGetImage",
          "ecr:PutImage",
          "ecr:InitiateLayerUpload",
          "ecr:UploadLayerPart",
          "ecr:CompleteLayerUpload",
          "ecr:DescribeRepositories",
          "ecr:ListImages"
        ]
        Resource = aws_ecr_repository.app.arn
      },
      # Lambda 関数コード更新権限
      {
        Effect = "Allow"
        Action = [
          "lambda:UpdateFunctionCode",
          "lambda:GetFunction",
          "lambda:GetFunctionConfiguration"
        ]
        Resource = aws_lambda_function.app.arn
      },
      # S3 静的アセットバケット同期権限
      {
        Effect = "Allow"
        Action = [
          "s3:ListBucket",
          "s3:GetObject",
          "s3:PutObject",
          "s3:DeleteObject"
        ]
        Resource = [
          aws_s3_bucket.static.arn,
          "${aws_s3_bucket.static.arn}/*"
        ]
      },
      # CloudFront キャッシュ無効化権限
      {
        Effect = "Allow"
        Action = [
          "cloudfront:CreateInvalidation",
          "cloudfront:GetInvalidation"
        ]
        Resource = aws_cloudfront_distribution.main.arn
      }
    ]
  })
}

# 7. Runner 登録用ローカルファイル出力
resource "local_file" "runner_cert" {
  content         = tls_locally_signed_cert.client.cert_pem
  filename        = "${path.module}/runner_credentials/client.crt"
  file_permission = "0600"
}

resource "local_file" "runner_key" {
  content         = tls_private_key.client.private_key_pem
  filename        = "${path.module}/runner_credentials/client.key"
  file_permission = "0600"
}

resource "local_file" "ca_cert" {
  content         = tls_self_signed_cert.ca.cert_pem
  filename        = "${path.module}/runner_credentials/ca.crt"
  file_permission = "0600"
}
