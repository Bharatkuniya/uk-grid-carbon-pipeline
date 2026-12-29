output "ecr_repository_url" {
  description = "Push the pipeline image here"
  value       = aws_ecr_repository.pipeline.repository_url
}

output "raw_bucket" {
  value = aws_s3_bucket.raw.bucket
}

output "rds_endpoint" {
  value = aws_db_instance.postgres.address
}

output "log_group" {
  value = aws_cloudwatch_log_group.pipeline.name
}
