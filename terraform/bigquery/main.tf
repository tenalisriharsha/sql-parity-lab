# Maps the lab's five `--schema` column types (see sql_parity_lab/gen/schema.py)
# onto the BigQuery standard SQL types `sql-parity-lab cost`/`diff` implicitly
# assume. array_int becomes a REPEATED INT64 field rather than its own type --
# BigQuery has no distinct "array" type, just a mode on a scalar field.
locals {
  bigquery_type_map = {
    int       = "INT64"
    float     = "FLOAT64"
    string    = "STRING"
    timestamp = "TIMESTAMP"
    array_int = "INT64"
  }

  schema_fields = [
    for c in var.columns : {
      name = c.name
      type = local.bigquery_type_map[c.type]
      mode = c.type == "array_int" ? "REPEATED" : "NULLABLE"
    }
  ]
}

resource "google_bigquery_dataset" "this" {
  project    = var.project
  dataset_id = var.dataset_id
  location   = var.location
  labels     = var.labels
}

resource "google_bigquery_table" "this" {
  project    = var.project
  dataset_id = google_bigquery_dataset.this.dataset_id
  table_id   = var.table_id
  labels     = var.labels

  deletion_protection = false

  schema = jsonencode(local.schema_fields)

  dynamic "time_partitioning" {
    for_each = var.partition_column == null ? [] : [var.partition_column]
    content {
      type  = "DAY"
      field = time_partitioning.value
    }
  }
}
