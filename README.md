# Sygnal monitoring

CloudWatch Logs -> Python collector -> Loki -> Grafana, CloudWatch (ECS), node_exporter (EC2), optional Cost Explorer -> Prometheus.

## Manual, once (AWS account)
1. Launch an Ubuntu EC2 in the Sygnal account (t3.medium, 30 GB). Open 3000 only to your office/VPN IP.
2. Create an IAM role with `aws/iam-policy.json`, attach it to the instance.
3. Containers need IMDS hop limit 2:
   `aws ec2 modify-instance-metadata-options --instance-id <id> --http-put-response-hop-limit 2 --http-tokens required`
4. Allow port 9100 on the target instances from the monitoring instance's security group only.

## Automated
    sudo ./setup.sh
Edit `.env` (region, log group prefixes), then run `sudo docker compose up -d` again.

## EC2 CPU, memory, disk
Targets need the SSM agent and a role with `AmazonSSMManagedInstanceCore`.
`AWS_REGION=us-east-1 aws/install-agent.sh i-xxx i-yyy`

## Cost dashboard (paid, off by default)
Cost Explorer API costs $0.01 per request. To turn on: enable Cost Explorer, set `COST_REFRESH_HOURS=24`
(about $0.30 a month), then `sudo docker compose --profile cost up -d --build`.

## Check
    docker compose logs -f log-collector
Dashboards are in the Grafana folder "Sygnal". To change them, edit `make_dashboards.py` and run it.

## Terraform (replaces the manual steps above)
    cd terraform
    cp terraform.tfvars.example terraform.tfvars   # fill in your IDs
    terraform init && terraform plan && terraform apply
Tag EC2 instances you want to monitor with `Monitoring=true`.
Grafana password: connect with SSM Session Manager, then `sudo cat /opt/sygnal/.env`.
First boot takes a few minutes; log: `/var/log/cloud-init-output.log`.
With `create_instance=false`, attach the instance profile to your server,
set its IMDS hop limit to 2, copy this folder there and run `sudo ./setup.sh`.

Uses the default VPC and your existing security group, which needs these rules (add them yourself):
- inbound 3000 from your office/VPN IP only
- inbound 9100 from the monitoring server (if app servers share the group: source = the group itself)
- outbound open (installs and AWS APIs)
