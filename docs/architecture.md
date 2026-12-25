# Architecture

```mermaid
flowchart LR
  subgraph sql["Azure SQL, free tier"]
    SRC[("shop.*<br/>demo source")]
    CTL[("ctl.source_object<br/>ctl.run_log")]
  end
  CTL -->|"what to copy"| ADF["Data Factory<br/>pl_ingest"]
  SRC --> ADF
  ADF -->|"1. Parquet"| LAND["ADLS Gen2<br/>landing"]
  ADF -->|"2. manifest"| LAND
  LAND -->|"file arrival"| JOB["Databricks job"]
  subgraph uc["Unity Catalog"]
    BR["bronze"] --> SI["silver"] --> GO["gold"]
    SI -.-> Q["quarantine<br/>schema drift"]
  end
  JOB --> BR
  GO --> WH["SQL warehouse"] --> PBI["Power BI, analysts"]
  ADF -.-> LAW["Log Analytics"] -.-> AL["Alerts"]
  JOB -.->|"failure email"| AL
```

## Who owns what

| Tool | Owns |
|---|---|
| `infra/bootstrap` | State storage, deploy identity, Databricks groups and service principals, Azure DevOps setup |
| Terraform, `infra/platform` | Everything in the resource group, role assignments, alerts, budget |
| Terraform, `infra/workspace` | Unity Catalog objects, grants, SQL warehouse |
| Data Factory JSON, `adf/` | Pipelines, datasets, linked services, triggers |
| `control/deploy.py` | Control tables, procedures, seed rows, the database user for Data Factory |
| Declarative Automation Bundle, `databricks/` | The job and its code |

No object is managed by two tools.

## One run

| Step | Where | What makes it safe |
|---|---|---|
| Fix the high watermark | `GetHighWatermark` | Taken from the source clock, minus five minutes, **before** the copy |
| Open the run log, build the query | `ctl.start_run` | The window starts ten minutes before the old watermark, for rows that committed late |
| Copy to `landing/<path>/run_id=<id>/` | `CopyRows` | A folder per run, so a retry overwrites only itself |
| Compare counts, move the watermark, close the log | `ctl.complete_run` | One transaction. If the counts differ, nothing moves |
| Publish the manifest | `PublishManifest` | Lists only the objects that succeeded |
| Bronze | `bronze.py` | Counts again, then replaces the rows of this run id |
| Silver | `silver.py` | Merges by primary key. An older version never replaces a newer one |
| Gold | `gold.py` | Rebuilt from Silver in one step per table |
| Report | `report.py` | Fails the job on schema drift or an unfinished load, after good data is published |

Every step can be repeated. A run that dies anywhere is completed by the next one.

## The contract is in the control row

`expected_schema` drives Silver. There is no code per table.

```json
[
  {"name": "order_id",   "type": "int",           "nullable": false},
  {"name": "quantity",   "type": "int",           "nullable": false, "check": "quantity > 0"},
  {"name": "unit_price", "type": "decimal(10,2)", "nullable": false, "check": "unit_price >= 0"}
]
```

| What arrives | What happens |
|---|---|
| A value that does not fit its type, a missing required value, a failed check | The row goes to `silver._quarantine` with every reason. The last good version stays in Silver |
| A new column | Kept in Bronze, recorded in `silver._schema_drift`, and the job fails after publishing |
| A missing or retyped column | The same, and rows that cannot be converted are quarantined |
| A row without a usable key | Quarantined, even if the control row calls the key nullable. A full load that has one deletes nothing, because nobody can tell which row it was |
| A full load with no rows | Reported. Silver keeps its rows, because an empty extract is more often a fault than a fact |

`check` is run as Spark SQL. Whoever can write to `ctl.source_object` can therefore run expressions in the job.
Data Factory can only read that table.

## Access

| Principal | landing | bronze | silver | gold |
|---|---|---|---|---|
| Data Factory identity | write | | | |
| Job service principal | read | write | write | write |
| `lakehouse-engineers` | | write | write | write |
| `lakehouse-analysts` | | | read | read |
| `lakehouse-readers` | | | | read |

People never get a role on the storage account. `infra/workspace/access.tf` holds this table as code, a Terraform
test checks it, and the smoke test logs in as a reader and expects Bronze and Silver to refuse.
Catalogs are bound to their own workspace, so dev cannot open prod.

## Decisions

1. [Two Terraform stacks](adr/0001-two-terraform-stacks.md)
2. [A manifest starts the Databricks job](adr/0002-a-manifest-starts-databricks.md)
3. [A user-assigned identity for Data Factory](adr/0003-user-assigned-identity.md)
4. [Public endpoints in the demo](adr/0004-public-endpoints.md)
5. [Gold is rebuilt on every run](adr/0005-gold-is-rebuilt.md)

## Moving to Fabric

| Today | In Fabric | Change |
|---|---|---|
| Data Factory pipeline | Fabric Data Factory pipeline | Datasets and linked services become connections. The control flow and procedures stay |
| ADLS Gen2 | OneLake | A shortcut to the existing containers first, so nothing has to be copied |
| Databricks job | Notebook or Spark job definition | `src/lakehouse` is plain Spark and Delta. Only `databricks/resources` is replaced |
| Unity Catalog grants | OneLake security and workspace roles | Rewritten |
| Control tables | SQL database in Fabric | Unchanged |
