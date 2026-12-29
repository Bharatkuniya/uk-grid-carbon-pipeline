variable "project" {
  description = "Name prefix for all resources"
  type        = string
  default     = "gridcarbon"
}

variable "aws_region" {
  description = "AWS region (eu-west-2 is London)"
  type        = string
  default     = "eu-west-2"
}

variable "image_tag" {
  description = "Tag of the pipeline image in ECR"
  type        = string
  default     = "latest"
}

variable "schedule_expression" {
  description = "When to run the pipeline (EventBridge Scheduler syntax, UTC)"
  type        = string
  default     = "cron(15 6 * * ? *)"
}

variable "db_instance_class" {
  description = "RDS instance size; db.t4g.micro is free-tier eligible"
  type        = string
  default     = "db.t4g.micro"
}

variable "alert_webhook_url" {
  description = "Optional Slack/Teams incoming webhook for alerts"
  type        = string
  default     = ""
  sensitive   = true
}
