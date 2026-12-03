variable "database_name" {
  description = "Name of the Glue Data Catalog database that holds the table."
  type        = string
}

variable "table_name" {
  description = "Name of the Glue table. Defaults to \"t\", matching the table name `sql-parity-lab cost`/`diff` assume for a `--schema` string."
  type        = string
  default     = "t"
}

variable "columns" {
  description = <<-EOT
    Table columns, mirroring the `--schema "name:type,..."` string passed to
    `sql-parity-lab cost`/`diff`. Each `type` must be one of the lab's five
    column types: int, float, string, timestamp, array_int.
  EOT
  type = list(object({
    name = string
    type = string
  }))

  validation {
    condition     = length(var.columns) > 0
    error_message = "columns must declare at least one column."
  }

  validation {
    condition = alltrue([
      for c in var.columns : contains(["int", "float", "string", "timestamp", "array_int"], c.type)
    ])
    error_message = "Each column's type must be one of: int, float, string, timestamp, array_int."
  }

  validation {
    condition     = length(distinct([for c in var.columns : c.name])) == length(var.columns)
    error_message = "Column names in columns must be unique."
  }
}

variable "partition_column" {
  description = "Optional column name from `columns` to declare as the table's single Glue partition key, mirroring `sql-parity-lab cost`'s `--partition-column`."
  type        = string
  default     = null

  validation {
    condition     = var.partition_column == null ? true : contains([for c in var.columns : c.name], var.partition_column)
    error_message = "partition_column, if set, must name a column declared in columns."
  }
}

variable "s3_location" {
  description = "s3:// URI where this table's data lives."
  type        = string

  validation {
    condition     = can(regex("^s3://", var.s3_location))
    error_message = "s3_location must be an s3:// URI."
  }
}

variable "workgroup_name" {
  description = "Name of the Athena workgroup created to query this table."
  type        = string
}

variable "query_result_location" {
  description = "s3:// URI where the Athena workgroup writes query results."
  type        = string

  validation {
    condition     = can(regex("^s3://", var.query_result_location))
    error_message = "query_result_location must be an s3:// URI."
  }
}

variable "tags" {
  description = "Tags applied to the Glue database and the Athena workgroup."
  type        = map(string)
  default     = {}
}
