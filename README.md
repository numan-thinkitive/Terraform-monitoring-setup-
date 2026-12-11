
# Sygnal Monitoring: Setup Guide

> Status: file syntax was checked where possible. The stack and the Terraform code have not yet been run against the Sygnal account.

## 1. What this setup does

| You want to see | Data comes from | Stored in | Dashboard |
|---|---|---|---|
| Live application logs | CloudWatch Logs, read by a Python collector | Loki (7 days) | Sygnal - Live Logs |
| ECS CPU and memory | CloudWatch metrics | CloudWatch | Sygnal - ECS |
| EC2 CPU, memory, disk, network | node_exporter on each server | Prometheus (30 days or 2 GB) | Sygnal - EC2 |
| AWS cost (optional) | Cost Explorer API | Prometheus | Sygnal - AWS Cost |

```mermaid
flowchart LR
  CWL[CloudWatch Logs] --> C[Python collector] --> L[Loki] --> G[Grafana]
  CWM[CloudWatch ECS metrics] --> G
  EC2[node_exporter on EC2] --> P[Prometheus] --> G
  CE[Cost Explorer] -.optional.-> X[Cost exporter] -.-> P
  U[You, port 3000] --> G
```

## 2. Words used here

- **Grafana**: the website where you see dashboards.
- **Data source**: a connection from Grafana to a place that holds data.
- **Prometheus**: collects numbers (CPU, memory) every minute.
- **Loki**: stores logs.
- **Collector / exporter**: a small program that fetches data and passes it on.
- **node_exporter**: runs on a server and reports its CPU, memory, disk and network.
- **SSM**: AWS service that runs commands on EC2 without SSH.
- **Instance role**: gives a server AWS permissions without access keys.

## 3. Files

| File | Purpose |
|---|---|
| `terraform/main.tf` | Creates the AWS resources |
| `terraform/terraform.tfvars.example` | Your values (copy to `terraform.tfvars`) |
| `setup.sh` | Installs Docker, creates `.env`, starts the containers |
| `docker-compose.yml` | Defines the containers |
| `.env.example` | Settings template |
| `collector/collector.py` | CloudWatch Logs to Loki |
| `cost-exporter/exporter.py` | Cost Explorer to Prometheus |
| `prometheus/prometheus.yml` | What Prometheus collects |
| `loki/loki-config.yaml` | Log storage and retention |
| `grafana/provisioning/` | Creates data sources and loads dashboards |
| `grafana/dashboards/` | The four dashboards |
| `make_dashboards.py` | Generates the dashboard files |
| `aws/iam-policy.json` | AWS permissions |
| `aws/install-agent.sh` | Manual node_exporter install (not needed with Terraform) |

## 4. Before you start

- Terraform 1.5 or newer and AWS CLI, logged in to the **Sygnal** account. Check with `aws sts get-caller-identity`.
- A default VPC with a default subnet in zone `a` of your region.
- The ID of your existing security group (in the default VPC).
- Application servers: Ubuntu or Debian, with SSM working (role includes `AmazonSSMManagedInstanceCore`).

### Security group rules (add manually)

| Direction | Port | Source / destination |
|---|---|---|
| Inbound | 3000 | Your office/VPN IP only |
| Inbound, on application servers | 9100 | The monitoring server's security group |
| Outbound | All | Internet and AWS APIs |

If both sides use the same group, the 9100 source is the group itself.

## 5. Install with Terraform

```bash
unzip sygnal-monitoring.zip
cd sygnal-monitoring/terraform
cp terraform.tfvars.example terraform.tfvars
nano terraform.tfvars
terraform init
terraform plan     # read this first
terraform apply
```

| Variable | Meaning | Default |
|---|---|---|
| `region` | AWS region | `us-east-1` |
| `security_group_id` | Existing security group | none, required |
| `create_instance` | `true` creates a new server | `true` |
| `instance_type` | Server size | `t3.medium` |
| `log_group_prefixes` | Which log groups to collect | `/ecs/` |

Set these **before the first apply**. Changing `region` or `log_group_prefixes` later does not reconfigure a running server.

### What gets created

- IAM role, policy and instance profile `sygnal-monitoring`
- EC2 server (Ubuntu 24.04, 30 GB encrypted disk, public IP)
- SSM association `sygnal-node-exporter`

No VPC or security group is created.

### What happens on first boot

1. The project files are unpacked to `/opt/sygnal`.
2. `setup.sh` installs Docker and Docker Compose.
3. A Grafana password is generated in `.env`.
4. The containers are built and started.

This takes a few minutes.

## 6. Using an existing server instead

Set `create_instance = false` and apply. Then:

1. Attach the `sygnal-monitoring` instance profile to the server. A server can have only one role, so if it already has one, add the permissions from `aws/iam-policy.json` to that role instead.
2. Allow containers to use the role:
   ```bash
   aws ec2 modify-instance-metadata-options --instance-id <id> \
     --http-put-response-hop-limit 2 --http-tokens required
   ```
3. Copy the project folder to the server, set the region in `.env.example`, and run `sudo ./setup.sh`.

## 7. Add servers to monitor

Tag each EC2 instance with `Monitoring=true`. SSM then installs node_exporter.

```bash
aws ec2 create-tags --resources i-xxxx --tags Key=Monitoring,Value=true
```

Prometheus lists all running instances in the region. Those without node_exporter or the 9100 rule show as down.

## 8. Log in and check

1. Open the `grafana_url` shown by Terraform.
2. User is `admin`. Get the password:
   ```bash
   aws ssm start-session --target <instance_id>   # needs the Session Manager plugin
   sudo cat /opt/sygnal/.env
   ```
3. Check the containers:
   ```bash
   cd /opt/sygnal
   sudo docker compose ps
   sudo docker compose logs --tail=50 log-collector
   ```

## 9. How the log collector works

- Finds log groups starting with your prefixes (rechecks every 5 minutes).
- Reads new events about every 10 seconds, longer if there are many groups.
- On first start it reads the last 5 minutes.
- After downtime it catches up at most about 1 hour.
- Labels each log with `account=sygnal` and `log_group`.

To change the prefixes on a running server:

```bash
cd /opt/sygnal
sudo nano .env      # LOG_GROUP_PREFIXES=/ecs/,/aws/lambda/
sudo docker compose up -d log-collector
```

## 10. Dashboards

| Dashboard | Shows | How to use |
|---|---|---|
| ECS | Cluster and service CPU and memory | Pick cluster and service |
| EC2 | CPU, memory, disk `/`, network | Pick instances |
| Live Logs | Error count and log lines | Pick log group, type in search |
| AWS Cost | Today, yesterday, month to date, by service | Needs the cost exporter |

Dashboards cannot be saved from the Grafana screen. Edit `make_dashboards.py`, run `python3 make_dashboards.py`, and copy the JSON files to the server.

## 11. Cost

| Item | Charge |
|---|---|
| Grafana, Loki, Prometheus | No licence fee |
| EC2, disk, public IP (new server) | Billed by AWS |
| ECS dashboard queries | `GetMetricData`, $0.01 per 1,000 metrics |
| Cost exporter | $0.01 per request, **off by default** |

To turn on cost data: enable Cost Explorer in Billing, set `COST_REFRESH_HOURS=24` in `.env`, then:

```bash
sudo docker compose --profile cost up -d --build
```

## 12. Troubleshooting

| Problem | Check |
|---|---|
| Grafana does not open | Port 3000 rule, your current IP, `/var/log/cloud-init-output.log` |
| `watching 0 log groups` | Prefix and region in `.env` |
| `AccessDenied` or no credentials | Instance role attached, hop limit 2 |
| EC2 dashboard empty | Tag, SSM status, port 9100, `systemctl status prometheus-node-exporter` |
| ECS dashboard empty | Region, cluster selected, role permissions |
| Cost dashboard empty | Exporter is off by default |

## 13. Security and maintenance

- Grafana uses plain HTTP. Add HTTPS before wider use.
- Logs may contain sensitive data, so limit who can log in.
- Keep `.env` and `terraform.tfstate` private.
- `terraform destroy` deletes the server **and its stored logs and metrics**.
- Alerts are not included yet.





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



