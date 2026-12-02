# The Terraform modules: declaring the matching infrastructure, never applying it

`terraform/athena/` and `terraform/bigquery/` are Phase 5: two small,
independent Terraform modules that provision the Athena and BigQuery
tables a `sql-parity-lab cost`/`diff` schema string describes, so a
repo's real infrastructure declaration and the schema it hands to this
lab can stay in sync by eye.

**Neither module is ever applied by this repository, in CI or otherwise.**
Both are validated with `terraform fmt -check` and `terraform validate`
only -- static checks that never contact AWS or GCP -- plus a mocked
provider so their resource logic is exercised in `terraform test` without
real credentials. See [What this is not](../README.md#what-this-is-not)
for why: this lab's parity results come from the documented rule catalog
and local engine models, never from a live account.

## Why these modules exist

`sql-parity-lab cost "SELECT a, b FROM t WHERE dt = '2024-01-01'" --schema
"a:int,b:int,dt:string" --row-count 1000000 --partition-column dt
--partitions 365` asks a user to describe a table by hand on the command
line. If that table is real, its Terraform declaration and this
`--schema` string tend to drift apart silently -- a column gets added to
one and not the other. Both modules take the same shape of input
(a list of `{name, type}` columns plus an optional single partition
column) so a user can review them side by side with the CLI invocation
and catch drift by eye, not by building any automatic sync between them
(there isn't one).

## `terraform/athena/`

Provisions:

- `aws_glue_catalog_database` -- the Glue database.
- `aws_glue_catalog_table` -- an external Parquet table pointing at
  `var.s3_location`, with Glue partition keys (not regular columns) for
  whichever column `var.partition_column` names, mirroring how
  `--partition-column` pulls one column out of `--schema` for partition
  pruning.
- `aws_athena_workgroup` -- the workgroup a query against that table
  would run under, with its query-result output location pinned to
  `var.query_result_location`.

### Inputs

| Variable | Type | Required | Notes |
| --- | --- | --- | --- |
| `database_name` | `string` | yes | Glue database name. |
| `table_name` | `string` | no (`"t"`) | Glue table name. |
| `columns` | `list(object({name=string, type=string}))` | yes | Mirrors `--schema`; `type` must be one of `int`, `float`, `string`, `timestamp`, `array_int`. |
| `partition_column` | `string` | no | Must name a column in `columns`. |
| `s3_location` | `string` | yes | `s3://...` URI for the table's data. |
| `workgroup_name` | `string` | yes | Athena workgroup name. |
| `query_result_location` | `string` | yes | `s3://...` URI for query results. |
| `tags` | `map(string)` | no (`{}`) | Applied to the database and workgroup. |

### Outputs

`database_name`, `database_arn`, `table_name`, `table_arn`,
`workgroup_name`, `workgroup_arn`.

### Column type mapping

| Lab type (`--schema`) | Glue/Athena SQL type |
| --- | --- |
| `int` | `bigint` |
| `float` | `double` |
| `string` | `string` |
| `timestamp` | `timestamp` |
| `array_int` | `array<bigint>` |

## `terraform/bigquery/`

Provisions:

- `google_bigquery_dataset` -- the dataset.
- `google_bigquery_table` -- a table in that dataset, with its `schema`
  built from `var.columns` and, if `var.partition_column` is set, day
  (`"DAY"`) time partitioning on that field.

### Inputs

| Variable | Type | Required | Notes |
| --- | --- | --- | --- |
| `project` | `string` | no | Defaults to the provider's project. |
| `dataset_id` | `string` | yes | BigQuery dataset id. |
| `location` | `string` | no (`"US"`) | Dataset location. |
| `table_id` | `string` | no (`"t"`) | Table id. |
| `columns` | `list(object({name=string, type=string}))` | yes | Same shape and type set as the Athena module. |
| `partition_column` | `string` | no | Must name a column in `columns` **declared with type `"timestamp"`** -- BigQuery time partitioning needs a TIMESTAMP/DATE/DATETIME field, and `timestamp` is the only one of the lab's five types that qualifies. |
| `labels` | `map(string)` | no (`{}`) | Applied to the dataset and table. |

### Outputs

`dataset_id`, `dataset_self_link`, `table_id`, `table_self_link`.

### Column type mapping

| Lab type (`--schema`) | BigQuery type | Mode |
| --- | --- | --- |
| `int` | `INT64` | `NULLABLE` |
| `float` | `FLOAT64` | `NULLABLE` |
| `string` | `STRING` | `NULLABLE` |
| `timestamp` | `TIMESTAMP` | `NULLABLE` |
| `array_int` | `INT64` | `REPEATED` |

BigQuery has no separate array type; `array_int` becomes a repeated
`INT64` field, which is how the BigQuery API represents an array column.

## Validation and testing

Both modules declare `required_version = ">= 1.9.0"` so that the
`partition_column` validation blocks, which reference `var.columns` from
inside `var.partition_column`'s own validation (cross-variable
validation references), are supported.

```bash
cd terraform/athena    # or terraform/bigquery
terraform fmt -check -diff
terraform init -backend=false
terraform validate
terraform test
```

`terraform validate` only checks configuration syntax and internal
consistency -- it never contacts AWS or GCP and needs no credentials.
`terraform test` runs each module's `*.tftest.hcl` test suite against a
[`mock_provider`](https://developer.hashicorp.com/terraform/language/tests/mocking),
which fabricates plausible resource values instead of calling a real
API, so the modules' resource and validation logic (partition-key
wiring, the type maps above, the rejection of a bad `partition_column`)
is exercised without any real cloud credentials and without ever running
`terraform plan` or `terraform apply` against a real account.
`.github/workflows/terraform.yml` runs all four commands, per module, on
every push/PR that touches `terraform/`.

## What's deliberately not modeled

- **No IAM beyond what each resource needs to exist.** Neither module
  grants query access, cross-account access, or any IAM policy/role --
  that is specific to a user's own account structure and out of scope
  for a lab that mirrors a schema, not a security posture.
- **No data loading.** `s3_location` and the BigQuery table are declared
  empty; populating them (e.g. with the same rows `sql-parity-lab diff`
  generates via Hypothesis) is left to the user.
- **No remote state / backend configuration.** Both modules are plain,
  backend-less configurations meant to be copied into a user's own root
  module (with their own backend) or run standalone for review; neither
  ships a `backend` block.
- **No `terraform plan`/`terraform apply`, ever, including in CI.** Per
  this project's ground rules (see the README's "What this is not"),
  only `fmt`, `validate`, and a mocked `terraform test` run against these
  modules in this repository.
