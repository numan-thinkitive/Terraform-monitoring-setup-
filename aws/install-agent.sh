#!/usr/bin/env bash
# Installs node_exporter on Ubuntu/Debian instances through SSM Run Command.
# Usage: ./install-agent.sh i-aaa i-bbb ...
set -euo pipefail
[ $# -gt 0 ] || { echo "usage: $0 INSTANCE_ID..."; exit 1; }
aws ssm send-command --region "${AWS_REGION:-us-east-1}" --instance-ids "$@" --document-name AWS-RunShellScript \
  --parameters 'commands=["apt-get update","apt-get install -y prometheus-node-exporter"]' \
  --query Command.CommandId --output text
