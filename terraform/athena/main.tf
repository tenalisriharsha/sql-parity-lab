# Maps the lab's five `--schema` column types (see sql_parity_lab/gen/schema.py)
# onto the Glue/Athena SQL types `sql-parity-lab cost`/`diff` implicitly assume.
locals {
  glue_type_map = {
    int       = "bigint"
    float     = "double"
    string    = "string"
    timestamp = "timestamp"
    array_int = "array<bigint>"
  }

  storage_columns = [
    for c in var.columns : {
      name = c.name
      type = local.glue_type_map[c.type]
    }
    if c.name != var.partition_column
  ]

  partition_keys = [
    for c in var.columns : {
      name = c.name
      type = local.glue_type_map[c.type]
    }
    if c.name == var.partition_column
  ]
}

resource "aws_glue_catalog_database" "this" {
  name = var.database_name
  tags = var.tags
}

resource "aws_glue_catalog_table" "this" {
  name          = var.table_name
  database_name = aws_glue_catalog_database.this.name
  table_type    = "EXTERNAL_TABLE"

  parameters = {
    EXTERNAL       = "TRUE"
    classification = "parquet"
  }

  storage_descriptor {
    location      = var.s3_location
    input_format  = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat"

    ser_de_info {
      serialization_library = "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"
    }

    dynamic "columns" {
      for_each = local.storage_columns
      content {
        name = columns.value.name
        type = columns.value.type
      }
    }
  }

  dynamic "partition_keys" {
    for_each = local.partition_keys
    content {
      name = partition_keys.value.name
      type = partition_keys.value.type
    }
  }
}

resource "aws_athena_workgroup" "this" {
  name = var.workgroup_name

  configuration {
    enforce_workgroup_configuration    = true
    publish_cloudwatch_metrics_enabled = true

    result_configuration {
      output_location = var.query_result_location
    }
  }

  tags = var.tags
}
