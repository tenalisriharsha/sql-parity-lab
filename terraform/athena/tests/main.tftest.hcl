mock_provider "aws" {}

variables {
  database_name         = "parity_lab"
  s3_location           = "s3://parity-lab-bucket/data"
  workgroup_name        = "parity_lab_wg"
  query_result_location = "s3://parity-lab-bucket/results"
  columns = [
    { name = "a", type = "int" },
    { name = "b", type = "string" },
  ]
}

# --- happy path: no partition column -------------------------------------

run "creates_database_table_and_workgroup_without_partition" {
  command = plan

  assert {
    condition     = aws_glue_catalog_database.this.name == "parity_lab"
    error_message = "database name should mirror var.database_name"
  }

  assert {
    condition     = aws_glue_catalog_table.this.name == "t"
    error_message = "table_name should default to \"t\""
  }

  assert {
    condition     = aws_glue_catalog_table.this.database_name == "parity_lab"
    error_message = "table should belong to the created database"
  }

  assert {
    condition     = aws_glue_catalog_table.this.table_type == "EXTERNAL_TABLE"
    error_message = "table should be declared EXTERNAL_TABLE"
  }

  assert {
    condition     = aws_glue_catalog_table.this.storage_descriptor[0].location == "s3://parity-lab-bucket/data"
    error_message = "storage location should mirror var.s3_location"
  }

  assert {
    condition     = length(aws_glue_catalog_table.this.storage_descriptor[0].columns) == 2
    error_message = "with no partition_column, every declared column should become a storage column"
  }

  assert {
    condition     = length(aws_glue_catalog_table.this.partition_keys) == 0
    error_message = "with no partition_column, there should be no Glue partition keys"
  }

  assert {
    condition     = aws_athena_workgroup.this.name == "parity_lab_wg"
    error_message = "workgroup name should mirror var.workgroup_name"
  }

  assert {
    condition     = aws_athena_workgroup.this.configuration[0].result_configuration[0].output_location == "s3://parity-lab-bucket/results"
    error_message = "workgroup output location should mirror var.query_result_location"
  }

  assert {
    condition     = aws_athena_workgroup.this.configuration[0].enforce_workgroup_configuration == true
    error_message = "workgroup should enforce its own configuration"
  }

  assert {
    condition     = length(aws_glue_catalog_database.this.tags) == 0
    error_message = "tags should default to an empty map"
  }
}

# --- happy path: partition column wiring ----------------------------------

run "wires_partition_column_as_glue_partition_key" {
  command = plan

  variables {
    columns = [
      { name = "a", type = "int" },
      { name = "b", type = "string" },
      { name = "dt", type = "timestamp" },
    ]
    partition_column = "dt"
  }

  assert {
    condition     = length(aws_glue_catalog_table.this.partition_keys) == 1
    error_message = "the named partition_column should become exactly one Glue partition key"
  }

  assert {
    condition     = aws_glue_catalog_table.this.partition_keys[0].name == "dt"
    error_message = "the Glue partition key should be named after var.partition_column"
  }

  assert {
    condition     = aws_glue_catalog_table.this.partition_keys[0].type == "timestamp"
    error_message = "the Glue partition key type should follow the same type map as storage columns"
  }

  assert {
    condition     = length(aws_glue_catalog_table.this.storage_descriptor[0].columns) == 2
    error_message = "the partition column must be excluded from the regular storage columns"
  }

  assert {
    condition     = !contains([for c in aws_glue_catalog_table.this.storage_descriptor[0].columns : c.name], "dt")
    error_message = "the partition column name must not also appear among storage columns"
  }
}

# --- column type mapping ----------------------------------------------------

run "maps_all_five_column_types_to_glue_types" {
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
    condition = {
      for c in aws_glue_catalog_table.this.storage_descriptor[0].columns : c.name => c.type
      } == {
      a = "bigint"
      b = "double"
      c = "string"
      d = "timestamp"
      e = "array<bigint>"
    }
    error_message = "lab column types must map to the documented Glue/Athena SQL types"
  }
}

# --- defaults ----------------------------------------------------------------

run "table_name_and_tags_use_documented_defaults" {
  command = plan

  assert {
    condition     = aws_glue_catalog_table.this.name == "t"
    error_message = "table_name default should be \"t\""
  }

  assert {
    condition     = length(aws_athena_workgroup.this.tags) == 0
    error_message = "tags default should be an empty map"
  }
}

run "custom_table_name_and_tags_are_applied" {
  command = plan

  variables {
    table_name = "custom_table"
    tags       = { env = "test" }
  }

  assert {
    condition     = aws_glue_catalog_table.this.name == "custom_table"
    error_message = "table_name should override the default when set"
  }

  assert {
    condition     = aws_glue_catalog_database.this.tags == tomap({ env = "test" })
    error_message = "tags should be applied to the database"
  }

  assert {
    condition     = aws_athena_workgroup.this.tags == tomap({ env = "test" })
    error_message = "tags should be applied to the workgroup"
  }
}

# --- outputs -----------------------------------------------------------------

run "outputs_expose_the_created_resource_identifiers" {
  command = apply

  assert {
    condition     = output.database_name == "parity_lab"
    error_message = "database_name output should mirror var.database_name"
  }

  assert {
    condition     = output.table_name == "t"
    error_message = "table_name output should mirror the table's name"
  }

  assert {
    condition     = output.workgroup_name == "parity_lab_wg"
    error_message = "workgroup_name output should mirror var.workgroup_name"
  }

  assert {
    condition     = output.database_arn != null
    error_message = "database_arn output should be populated"
  }

  assert {
    condition     = output.table_arn != null
    error_message = "table_arn output should be populated"
  }

  assert {
    condition     = output.workgroup_arn != null
    error_message = "workgroup_arn output should be populated"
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

run "rejects_non_s3_s3_location" {
  command = plan

  variables {
    s3_location = "https://not-s3/data"
  }

  expect_failures = [var.s3_location]
}

run "rejects_non_s3_query_result_location" {
  command = plan

  variables {
    query_result_location = "https://not-s3/results"
  }

  expect_failures = [var.query_result_location]
}
