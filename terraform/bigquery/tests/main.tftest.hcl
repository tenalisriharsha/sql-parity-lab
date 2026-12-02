mock_provider "google" {}

variables {
  dataset_id = "parity_lab"
  columns = [
    { name = "a", type = "int" },
    { name = "b", type = "string" },
  ]
}

# --- happy path: no partition column -------------------------------------

run "creates_dataset_and_table_without_partition" {
  command = plan

  assert {
    condition     = google_bigquery_dataset.this.dataset_id == "parity_lab"
    error_message = "dataset_id should mirror var.dataset_id"
  }

  assert {
    condition     = google_bigquery_dataset.this.location == "US"
    error_message = "location should default to \"US\""
  }

  assert {
    condition     = google_bigquery_table.this.table_id == "t"
    error_message = "table_id should default to \"t\""
  }

  assert {
    condition     = google_bigquery_table.this.dataset_id == "parity_lab"
    error_message = "table should belong to the created dataset"
  }

  assert {
    condition     = google_bigquery_table.this.deletion_protection == false
    error_message = "deletion_protection should be disabled so the lab's own test tables can be torn down"
  }

  assert {
    condition     = length(google_bigquery_table.this.time_partitioning) == 0
    error_message = "with no partition_column, there should be no time_partitioning block"
  }

  assert {
    condition     = length(google_bigquery_dataset.this.labels) == 0
    error_message = "labels should default to an empty map"
  }
}

# --- happy path: day time partitioning --------------------------------------

run "wires_partition_column_as_day_time_partitioning" {
  command = plan

  variables {
    columns = [
      { name = "a", type = "int" },
      { name = "dt", type = "timestamp" },
    ]
    partition_column = "dt"
  }

  assert {
    condition     = length(google_bigquery_table.this.time_partitioning) == 1
    error_message = "a set partition_column should produce exactly one time_partitioning block"
  }

  assert {
    condition     = google_bigquery_table.this.time_partitioning[0].type == "DAY"
    error_message = "time_partitioning should always use DAY granularity"
  }

  assert {
    condition     = google_bigquery_table.this.time_partitioning[0].field == "dt"
    error_message = "time_partitioning should be keyed on var.partition_column"
  }
}

# --- column type mapping ----------------------------------------------------

run "maps_all_five_column_types_to_bigquery_types" {
  command = plan

  variables {
    columns = [
      { name = "a", type = "int" },
      { name = "b", type = "float" },
      { name = "c", type = "string" },
      { name = "d", type = "timestamp" },
      { name = "e", type = "array_int" },
    ]
  }

  assert {
    condition = jsondecode(google_bigquery_table.this.schema) == [
      { name = "a", type = "INT64", mode = "NULLABLE" },
      { name = "b", type = "FLOAT64", mode = "NULLABLE" },
      { name = "c", type = "STRING", mode = "NULLABLE" },
      { name = "d", type = "TIMESTAMP", mode = "NULLABLE" },
      { name = "e", type = "INT64", mode = "REPEATED" },
    ]
    error_message = "lab column types must map to the documented BigQuery types and modes"
  }
}

# --- defaults and overrides ---------------------------------------------------

run "project_table_id_and_labels_use_documented_defaults" {
  command = plan

  assert {
    condition     = google_bigquery_table.this.table_id == "t"
    error_message = "table_id default should be \"t\""
  }

  assert {
    condition     = length(google_bigquery_table.this.labels) == 0
    error_message = "labels default should be an empty map"
  }
}

run "custom_table_id_location_and_labels_are_applied" {
  command = plan

  variables {
    table_id = "custom_table"
    location = "EU"
    labels   = { env = "test" }
  }

  assert {
    condition     = google_bigquery_table.this.table_id == "custom_table"
    error_message = "table_id should override the default when set"
  }

  assert {
    condition     = google_bigquery_dataset.this.location == "EU"
    error_message = "location should override the default when set"
  }

  assert {
    condition     = google_bigquery_dataset.this.labels == tomap({ env = "test" })
    error_message = "labels should be applied to the dataset"
  }

  assert {
    condition     = google_bigquery_table.this.labels == tomap({ env = "test" })
    error_message = "labels should be applied to the table"
  }
}

# --- outputs -----------------------------------------------------------------

run "outputs_expose_the_created_resource_identifiers" {
  command = apply

  assert {
    condition     = output.dataset_id == "parity_lab"
    error_message = "dataset_id output should mirror var.dataset_id"
  }

  assert {
    condition     = output.table_id == "t"
    error_message = "table_id output should mirror the table's id"
  }

  assert {
    condition     = output.dataset_self_link != null
    error_message = "dataset_self_link output should be populated"
  }

  assert {
    condition     = output.table_self_link != null
    error_message = "table_self_link output should be populated"
  }
}

# --- validation failures ------------------------------------------------------

run "rejects_empty_columns" {
  command = plan

  variables {
    columns = []
  }

  expect_failures = [var.columns]
}

run "rejects_unknown_column_type" {
  command = plan

  variables {
    columns = [{ name = "a", type = "decimal" }]
  }

  expect_failures = [var.columns]
}

run "rejects_duplicate_column_names" {
  command = plan

  variables {
    columns = [
      { name = "a", type = "int" },
      { name = "a", type = "string" },
    ]
  }

  expect_failures = [var.columns]
}

run "rejects_unknown_partition_column" {
  command = plan

  variables {
    partition_column = "does_not_exist"
  }

  expect_failures = [var.partition_column]
}

run "rejects_partition_column_not_declared_as_timestamp" {
  command = plan

  variables {
    columns = [
      { name = "a", type = "int" },
      { name = "b", type = "string" },
    ]
    partition_column = "b"
  }

  expect_failures = [var.partition_column]
}
