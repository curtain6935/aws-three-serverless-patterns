# ==============================================================================
# Application Load Balancer (ALB) for ECS Fargate
# ==============================================================================

resource "random_password" "origin_verify_header" {
  length  = 32
  special = false
}

resource "aws_lb" "main" {
  name               = "${var.app_name}-alb"
  internal           = false
  load_balancer_type = "application"
  security_groups    = [aws_security_group.alb.id]
  subnets            = [aws_subnet.public_1.id, aws_subnet.public_2.id]

  enable_deletion_protection = false

  tags = {
    Name = "${var.app_name}-alb"
  }
}

resource "aws_lb_target_group" "app" {
  name        = "${var.app_name}-tg"
  port        = 8080
  protocol    = "HTTP"
  vpc_id      = aws_vpc.main.id
  target_type = "ip"

  health_check {
    enabled             = true
    path                = "/healthz"
    port                = "8080"
    protocol            = "HTTP"
    matcher             = "200"
    interval            = 15
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  lifecycle {
    create_before_destroy = true
  }

  tags = {
    Name = "${var.app_name}-tg"
  }
}

# HTTP リスナー (ポート 80)
# CloudFront 経由 (X-Origin-Verify 一致) のみ Target Group へ転送し、直接アクセスは 403 遮断
resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.main.arn
  port              = 80
  protocol          = "HTTP"

  # デフォルトアクション: 直接アクセスは 403 遮断
  default_action {
    type = "fixed-response"
    fixed_response {
      content_type = "text/plain"
      message_body = "Access denied: Request must originate from CloudFront."
      status_code  = "403"
    }
  }
}

# CloudFront からのアクセスを Target Group へフォワードするルール (カスタムドメイン未有効時の plain HTTP フォールバック)
resource "aws_lb_listener_rule" "forward_from_cloudfront_http" {
  count        = (var.enable_custom_domain && var.domain_name != "") ? 0 : 1
  listener_arn = aws_lb_listener.http.arn
  priority     = 10

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.app.arn
  }

  condition {
    http_header {
      http_header_name = "X-Origin-Verify"
      values           = [random_password.origin_verify_header.result]
    }
  }
}

# HTTPS リスナー (ポート 443: post-cname によるカスタムドメイン有効化時に自動有効化)
# CloudFront からの Host ヘッダー転送 (AllViewer) と組み合わせることで、追加 CNAME なしで domain_name の証明書をそのまま使用
resource "aws_lb_listener" "https" {
  count             = (var.enable_custom_domain && var.domain_name != "") ? 1 : 0
  load_balancer_arn = aws_lb.main.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = var.aws_region == "us-east-1" ? aws_acm_certificate_validation.cert[0].certificate_arn : aws_acm_certificate_validation.alb[0].certificate_arn

  # デフォルトアクション: 直接アクセスは 403 遮断
  default_action {
    type = "fixed-response"
    fixed_response {
      content_type = "text/plain"
      message_body = "Access denied: Request must originate from CloudFront."
      status_code  = "403"
    }
  }
}

# CloudFront からの HTTPS アクセスを Target Group へフォワードするルール
resource "aws_lb_listener_rule" "forward_from_cloudfront_https" {
  count        = (var.enable_custom_domain && var.domain_name != "") ? 1 : 0
  listener_arn = aws_lb_listener.https[0].arn
  priority     = 10

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.app.arn
  }

  condition {
    http_header {
      http_header_name = "X-Origin-Verify"
      values           = [random_password.origin_verify_header.result]
    }
  }
}
