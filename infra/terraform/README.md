# AWS deployment (Terraform)

This provisions everything needed to run the pipeline daily in AWS (London region by default).

| Resource | Why |
|---|---|
| S3 bucket (versioned, encrypted, private, Glacier after 90 days) | Raw landing zone for API responses |
| ECR repository (scan on push) | Stores the pipeline Docker image |
| RDS PostgreSQL 16 (`db.t4g.micro`, encrypted, not public) | The warehouse |
| Secrets Manager secret | Holds `DATABASE_URL`; injected into the task at runtime |
| ECS cluster + Fargate task definition | Runs the container without managing servers |
| IAM roles | Execution role (pull image, write logs, read the one secret) and task role (write to the raw bucket only) |
| EventBridge Scheduler | Starts the task daily at 06:15 UTC, with 2 retries |
| CloudWatch log group | Task logs, kept 30 days |

## Deploy

```bash
cd infra/terraform
terraform init
terraform plan -var-file=example.tfvars
terraform apply -var-file=example.tfvars

# Build and push the image
REPO=$(terraform output -raw ecr_repository_url)
aws ecr get-login-password --region eu-west-2 | docker login --username AWS --password-stdin "${REPO%/*}"
docker build -t "$REPO:latest" ../..
docker push "$REPO:latest"
```

Tear down with `terraform destroy -var-file=example.tfvars`.

## Cost

RDS `db.t4g.micro` and a daily Fargate task that runs for under a minute fall within, or close to, the AWS free tier for a new account. Check current pricing before applying, and destroy the stack when you're not using it.

## Trade-offs (and what production would change)

- **Default VPC with a public IP on the task.** This keeps the example cheap, with no NAT gateway. In production the task would run in private subnets and reach the internet through a NAT gateway, with VPC endpoints for S3, ECR and Secrets Manager.
- **Local state.** Uncomment the S3 backend in `versions.tf` so the state is shared and locked.
- **`skip_final_snapshot = true`.** This suits a demo. Production would keep a final snapshot and enable deletion protection.
- **Alerts through a webhook.** An SNS topic with email subscriptions, plus a CloudWatch alarm on failed task runs, would be the AWS-native alternative.
