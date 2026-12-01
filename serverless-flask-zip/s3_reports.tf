# ==============================================================================
# S3 Bucket for Security Reports, Audit State & Operational Metrics
# ==============================================================================

resource "aws_s3_bucket" "reports" {
  bucket        = "${var.app_name}-reports-${data.aws_caller_identity.current.account_id}"
  force_destroy = true

  tags = {
    Name = "${var.app_name}-reports"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "reports" {
  bucket = aws_s3_bucket.reports.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "reports" {
  bucket = aws_s3_bucket.reports.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# CloudFront 標準アクセスログ配送用 (log-delivery-write ACL を許可)
resource "aws_s3_bucket_ownership_controls" "reports" {
  bucket = aws_s3_bucket.reports.id

  rule {
    object_ownership = "BucketOwnerPreferred"
  }
}

resource "aws_s3_bucket_acl" "reports" {
  bucket     = aws_s3_bucket.reports.id
  acl        = "log-delivery-write"
  depends_on = [aws_s3_bucket_ownership_controls.reports]
}

# ライフサイクルルール: ログやレポートは 30 日で Glacier 移行、180 日で完全削除
resource "aws_s3_bucket_lifecycle_configuration" "reports" {
  bucket = aws_s3_bucket.reports.id

  rule {
    id     = "logs-and-reports-glacier-30d-expire-180d"
    status = "Enabled"

    filter {}

    transition {
      days          = 30
      storage_class = "GLACIER"
    }

    expiration {
      days = 180
    }

    noncurrent_version_transition {
      noncurrent_days = 30
      storage_class   = "GLACIER"
    }

    noncurrent_version_expiration {
      noncurrent_days = 180
    }
  }
}
