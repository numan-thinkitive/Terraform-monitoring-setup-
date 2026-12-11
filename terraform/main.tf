terraform {
  required_version = ">= 1.5"
  required_providers {
    aws     = { source = "hashicorp/aws", version = "~> 5.0" }
    archive = { source = "hashicorp/archive", version = "~> 2.4" }
  }
}

provider "aws" { region = var.region }

variable "region" { default = "us-east-1" }
variable "security_group_id" {
  type        = string
  description = "Existing security group in the default VPC (not modified by Terraform)"
}
variable "create_instance" {
  default     = true
  description = "false = use an existing server (no new EC2 cost)"
}
variable "instance_type" { default = "t3.medium" }
variable "log_group_prefixes" { default = "/ecs/" }

data "aws_vpc" "default" { default = true }

data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
  filter {
    name   = "availability-zone"
    values = ["${var.region}a"]
  }
}

resource "aws_iam_role" "monitoring" {
  name = "sygnal-monitoring"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "ec2.amazonaws.com" } }]
  })
}

resource "aws_iam_role_policy" "monitoring" {
  name   = "read-monitoring-data"
  role   = aws_iam_role.monitoring.id
  policy = file("${path.module}/../aws/iam-policy.json")
}

resource "aws_iam_role_policy_attachment" "ssm" {
  role       = aws_iam_role.monitoring.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "monitoring" {
  name = "sygnal-monitoring"
  role = aws_iam_role.monitoring.name
}

# node_exporter on every instance tagged Monitoring=true
resource "aws_ssm_association" "node_exporter" {
  name             = "AWS-RunShellScript"
  association_name = "sygnal-node-exporter"
  targets {
    key    = "tag:Monitoring"
    values = ["true"]
  }
  parameters = {
    commands = "apt-get update && apt-get install -y prometheus-node-exporter"
  }
}

data "archive_file" "app" {
  type        = "zip"
  output_path = "${path.module}/app.zip"
  dynamic "source" {
    for_each = [for f in fileset("${path.module}/..", "**") : f
    if !startswith(f, "terraform/") && !startswith(f, "aws/") && f != ".env" && f != "README.md"]
    content {
      filename = source.value
      content  = file("${path.module}/../${source.value}")
    }
  }
}

data "aws_ssm_parameter" "ubuntu" {
  name = "/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id"
}

resource "aws_instance" "monitoring" {
  count                       = var.create_instance ? 1 : 0
  ami                         = data.aws_ssm_parameter.ubuntu.value
  instance_type               = var.instance_type
  subnet_id                   = data.aws_subnets.default.ids[0]
  associate_public_ip_address = true
  vpc_security_group_ids      = [var.security_group_id]
  iam_instance_profile        = aws_iam_instance_profile.monitoring.name

  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 2
  }
  root_block_device {
    volume_size = 30
    volume_type = "gp3"
    encrypted   = true
  }

  user_data_base64 = base64gzip(<<-SH
    #!/bin/bash
    set -euxo pipefail
    mkdir -p /opt/sygnal && cd /opt/sygnal
    echo '${filebase64(data.archive_file.app.output_path)}' | base64 -d > app.zip
    python3 -m zipfile -e app.zip .
    sed -i 's|^AWS_REGION=.*|AWS_REGION=${var.region}|; s|^LOG_GROUP_PREFIXES=.*|LOG_GROUP_PREFIXES=${var.log_group_prefixes}|' .env.example
    bash setup.sh
  SH
  )

  tags = { Name = "sygnal-monitoring" }
  lifecycle { ignore_changes = [ami] }
}

output "grafana_url" {
  value = var.create_instance ? "http://${aws_instance.monitoring[0].public_ip}:3000" : null
}
output "instance_id" { value = one(aws_instance.monitoring[*].id) }
output "instance_profile" { value = aws_iam_instance_profile.monitoring.name }
