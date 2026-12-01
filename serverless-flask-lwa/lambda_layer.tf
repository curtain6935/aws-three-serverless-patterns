# ==============================================================================
# Common Lambda Layer (Slack Notification & Operational Utilities)
# ==============================================================================

data "archive_file" "common_layer_zip" {
  type        = "zip"
  source_dir  = "${path.module}/lambda/layers/common"
  output_path = "${path.module}/lambda_common_layer.zip"
}

resource "aws_lambda_layer_version" "common" {
  layer_name               = "${var.app_name}-common-layer"
  description              = "Common Python utility for Slack Block Kit notification and operational utilities"
  filename                 = data.archive_file.common_layer_zip.output_path
  source_code_hash         = data.archive_file.common_layer_zip.output_base64sha256
  compatible_runtimes      = ["python3.12"]
  compatible_architectures = ["arm64"]
}
