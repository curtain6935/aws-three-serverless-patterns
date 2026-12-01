# ==============================================================================
# OpenTofu / Terraform Provider Configuration
# ==============================================================================

terraform {
  required_version = ">= 1.6.0"

  backend "s3" {}

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.50"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
    tls = {
      source  = "hashicorp/tls"
      version = "~> 4.0"
    }
    local = {
      source  = "hashicorp/local"
      version = "~> 2.4"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.4"
    }
  }
}

provider "aws" {
  region  = var.aws_region
  profile = var.aws_profile != "" ? var.aws_profile : null

  default_tags {
    tags = {
      Project      = var.app_name
      Environment  = var.environment
      ManagedBy    = "Terraform"
      Architecture = "Serverless-Flask-Zip"
    }
  }
}

# CloudFront / WAF / ACM (CloudFront用) は us-east-1 必須
provider "aws" {
  alias   = "us_east_1"
  region  = "us-east-1"
  profile = var.aws_profile != "" ? var.aws_profile : null

  default_tags {
    tags = {
      Project      = var.app_name
      Environment  = var.environment
      ManagedBy    = "Terraform"
      Architecture = "Serverless-Flask-Zip"
    }
  }
}
