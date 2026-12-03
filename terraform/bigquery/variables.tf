variable "project" {
  description = "GCP project id that owns the dataset. Omit to use the provider's default project."
  type        = string
  default     = null
}

variable "dataset_id" {
  description = "BigQuery dataset id."
  type        = string
}

variable "location" {
  description = "BigQuery dataset location (e.g. \"US\", \"EU\")."
  type        = string
  default     = "US"
}

variable "table_id" {
  description = "Name of the BigQuery table. Defaults to \"t\", matching the table name `sql-parity-lab cost`/`diff` assume for a `--schema` string."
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
  description = <<-EOT
    Optional column name from `columns` to day-partition the table on,
    mirroring `sql-parity-lab cost`'s `--partition-column`. Its declared type
    in `columns` must be "timestamp" -- BigQuery time partitioning requires a
    TIMESTAMP, DATE, or DATETIME field, and "timestamp" is the only one of
    the lab's five column types that qualifies.
  EOT
  type        = string
  default     = null

  validation {
    condition     = var.partition_column == null ? true : contains([for c in var.columns : c.name], var.partition_column)
    error_message = "partition_column, if set, must name a column declared in columns."
  }

  validation {
    condition = (
      var.partition_column == null
      ? true
      : contains([for c in var.columns : c.name if c.type == "timestamp"], var.partition_column)
    )
    error_message = "partition_column, if set, must name a column declared with type \"timestamp\" in columns."
  }
}

variable "labels" {
  description = "Labels applied to the dataset and the table."
  type        = map(string)
  default     = {}
}
