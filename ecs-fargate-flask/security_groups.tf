# ==============================================================================
# Security Groups: ALB & ECS Tasks Defense-in-Depth
# ==============================================================================

# ALB 用セキュリティグループ (CloudFront またはインターネットからの HTTP/HTTPS)
resource "aws_security_group" "alb" {
  name        = "${var.app_name}-alb-sg"
  description = "Security group for Application Load Balancer"
  vpc_id      = aws_vpc.main.id

  # HTTP (ポート 80: HTTPS リダイレクト用)
  ingress {
    description = "Allow HTTP from anywhere"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  # HTTPS (ポート 443)
  ingress {
    description = "Allow HTTPS from anywhere"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  # アウトバウンド: ECS タスク (ポート 8080) への転送 (VPC 内)
  egress {
    description = "Allow outbound to ECS tasks in VPC"
    from_port   = 8080
    to_port     = 8080
    protocol    = "tcp"
    cidr_blocks = [aws_vpc.main.cidr_block]
  }

  tags = {
    Name = "${var.app_name}-alb-sg"
  }
}

# ECS Fargate タスク用セキュリティグループ
# インバウンドは ALB からのポート 8080 のみ許可（直接インターネットからのアクセスは完全遮断）
resource "aws_security_group" "ecs_tasks" {
  name        = "${var.app_name}-ecs-tasks-sg"
  description = "Security group for ECS Fargate tasks"
  vpc_id      = aws_vpc.main.id

  ingress {
    description     = "Allow inbound HTTP from ALB only"
    from_port       = 8080
    to_port         = 8080
    protocol        = "tcp"
    security_groups = [aws_security_group.alb.id]
  }

  # アウトバウンド: ECR, S3, Cognito, CloudWatch Logs 通信用
  egress {
    description = "Allow all outbound traffic"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Name = "${var.app_name}-ecs-tasks-sg"
  }
}
