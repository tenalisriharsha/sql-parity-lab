output "dataset_id" {
  description = "Id of the created BigQuery dataset."
  value       = google_bigquery_dataset.this.dataset_id
}

output "dataset_self_link" {
  description = "Self-link URL of the created BigQuery dataset."
  value       = google_bigquery_dataset.this.self_link
}

output "table_id" {
  description = "Id of the created BigQuery table."
  value       = google_bigquery_table.this.table_id
}

output "table_self_link" {
  description = "Self-link URL of the created BigQuery table."
  value       = google_bigquery_table.this.self_link
}
