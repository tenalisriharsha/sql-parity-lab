output "database_name" {
  description = "Name of the created Glue Data Catalog database."
  value       = aws_glue_catalog_database.this.name
}

output "database_arn" {
  description = "ARN of the created Glue Data Catalog database."
  value       = aws_glue_catalog_database.this.arn
}

output "table_name" {
  description = "Name of the created Glue table."
  value       = aws_glue_catalog_table.this.name
}

output "table_arn" {
  description = "ARN of the created Glue table."
  value       = aws_glue_catalog_table.this.arn
}

output "workgroup_name" {
  description = "Name of the created Athena workgroup."
  value       = aws_athena_workgroup.this.name
}

output "workgroup_arn" {
  description = "ARN of the created Athena workgroup."
  value       = aws_athena_workgroup.this.arn
}
