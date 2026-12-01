# ==============================================================================
# Amazon S3 Bucket for Static Assets & Route Exceptions (Bypass Lambda)
# ==============================================================================

data "aws_caller_identity" "current" {}

# 静的アセット専用 S3 バケット
resource "aws_s3_bucket" "static" {
  bucket        = "${var.app_name}-static-${data.aws_caller_identity.current.account_id}"
  force_destroy = true

  tags = {
    Name        = "${var.app_name}-static-bucket"
    Environment = var.environment
  }
}

# パブリックアクセス完全遮断 (CloudFront OAC 経由のみ許可)
resource "aws_s3_bucket_public_access_block" "static" {
  bucket = aws_s3_bucket.static.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# サーバーサイド暗号化 (SSE-S3)
resource "aws_s3_bucket_server_side_encryption_configuration" "static" {
  bucket = aws_s3_bucket.static.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# CloudFront OAC のみを許可する S3 バケットポリシー
resource "aws_s3_bucket_policy" "static" {
  bucket = aws_s3_bucket.static.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AllowCloudFrontOACReadOnly"
        Effect    = "Allow"
        Principal = {
          Service = "cloudfront.amazonaws.com"
        }
        Action   = "s3:GetObject"
        Resource = "${aws_s3_bucket.static.arn}/*"
        Condition = {
          StringEquals = {
            "AWS:SourceArn" = aws_cloudfront_distribution.main.arn
          }
        }
      }
    ]
  })

  depends_on = [
    aws_s3_bucket_public_access_block.static,
    aws_cloudfront_distribution.main
  ]
}
