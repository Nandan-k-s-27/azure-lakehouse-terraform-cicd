# Azure Lakehouse as Code

[![CI](https://github.com/Nandan-k-s-27/azure-lakehouse-terraform-cicd/actions/workflows/ci.yml/badge.svg)](https://github.com/Nandan-k-s-27/azure-lakehouse-terraform-cicd/actions/workflows/ci.yml)

A complete Azure lakehouse that one pipeline builds in an empty subscription and one command removes. It copies
tables from Azure SQL through Data Factory and Databricks into a star schema, with a different set of readers for
each layer.

Two ideas carry it:

- **A new source is a row, not a new pipeline.** One generic pipeline reads a control table that says what to copy,
  where to put it and where it stopped last time.
- **No stored passwords.** Services use managed identities. The delivery pipeline uses tokens that live for minutes.

```mermaid
flowchart LR
  SRC[("Azure SQL<br/>source + control tables")] --> ADF["Data Factory<br/>one generic pipeline"]
  ADF -->|"Parquet, then a manifest"| LAND["ADLS Gen2<br/>landing"]
  LAND -->|"file arrival"| BR
  subgraph uc["Databricks and Unity Catalog"]
    BR["bronze"] --> SI["silver"] --> GO["gold"]
    SI -.-> Q["quarantine"]
  end
  GO --> PBI["Power BI or SQL"]
  ADF -.-> LAW["Log Analytics"] -.-> AL["Alerts"]
  subgraph cicd["Azure DevOps"]
    PL["validate, plan, approve,<br/>apply, deploy, smoke test"]
  end
  PL -->|"Terraform, ARM, bundle"| uc & ADF
```

## Status

| Part | State |
|---|---|
| Data Factory pipelines and control tables | Tested against a real SQL Server, with a small local runner for the pipeline JSON |
| Bronze, Silver, Gold | Tested on local Spark and Delta |
| Terraform | Validated and tested with mock providers |
| Bootstrap script, delivery pipeline, smoke test | Written and linted. **Not yet run against a live subscription** |

Expect to fix a permission or two on the first real run. [docs/cost.md](docs/cost.md) has an empty table for what
gets measured then.

## What happens when something goes wrong

| Event | Result |
|---|---|
| The copy dies halfway | The watermark does not move. The next run repeats the window, and the merge removes repeats |
| Rows commit late with an old timestamp | Each window ends five minutes ago and overlaps the last one by ten |
| Rows read and rows written differ | The run fails, the watermark stays, an alert fires |
| A source gets a new column | It lands, good data is published, and the job then fails with the name of the column |
| A row breaks a rule | It goes to quarantine with every reason. The last good version stays |
| One source is broken | The others still load |
| A full load arrives empty | Reported. Nothing is deleted |
| A full load arrives without usable keys | Its rows go to quarantine. Nothing is deleted |
| Two sources would share a table or a landing path | The control table refuses the second one |

Most rows of this table are a test in [`tests/adf`](tests/adf/test_ingest.py) or
[`databricks/tests`](databricks/tests/test_bronze_silver.py).

## Run the tests

No Azure account needed. Install [uv](https://docs.astral.sh/uv/), Docker and Terraform 1.17.

```bash
docker compose up --detach --wait sql     # SQL Server for the control tables
uv run pytest                             # Data Factory pipelines, control tables, consistency checks

docker compose run --rm --build spark     # Bronze, Silver, Gold. On Linux or macOS with Java 17:
                                          # cd databricks && uv run pytest

for stack in platform workspace; do
  terraform -chdir=infra/$stack init -backend=false && terraform -chdir=infra/$stack test
done
```

Each container may use 2 GB. On a small machine, run `docker compose stop` between the first two steps.
The Spark image takes a while to build the first time, and its tests need several minutes, or much longer when
memory is short.

## Deploy it

1. Push the repository to Azure DevOps, fill in `infra/bootstrap/bootstrap.env`, and run
   [`infra/bootstrap/bootstrap.sh`](infra/bootstrap/bootstrap.sh). It is the only manual step.
2. Run the pipeline. Dev deploys by itself, and prod waits for one approval that covers the saved plan.

The details, and what to do when an alert fires, are in the [runbook](docs/runbook.md). Dev is destroyed
every night to keep the bill small. See [cost](docs/cost.md).

## Find your way

```text
infra/bootstrap/    one script: state storage, deploy identity, Azure DevOps and Databricks account setup
infra/platform/     Terraform for everything in Azure
infra/workspace/    Terraform for Unity Catalog, grants and the SQL warehouse
adf/                Data Factory pipelines as JSON
source/  control/   the demo source; the control tables and procedures
databricks/         the job, its Python package and its tests
monitoring/         alerts, each with its KQL query
pipelines/          Azure DevOps delivery, and the nightly destroy of dev
.github/            the same checks on GitHub, for every push and pull request
tests/              local tests, and the smoke test for a deployed environment
docs/               architecture, decisions, runbook, cost
```

[Architecture](docs/architecture.md) explains one run step by step, who owns what, and how this would move to Fabric.

## Demo in four minutes

1. Run `control/demo_add_sources.sql`. It is two rows, and the only change.
2. Run `pl_ingest`. Two new tables appear in Silver.
3. As a reader, `SELECT * FROM bronze.shop_store` is refused, and `gold.fact_sales` works.
4. Show the pull request, the plan and the approval that deployed it.

## What I would change next

- Private endpoints and a hub network, as described in [ADR 4](docs/adr/0004-public-endpoints.md).
- Hard deletes in incremental sources. A watermark cannot see them; change tracking in the source can.
- An incremental Gold, once the rebuild takes long enough to matter.

## Licence

[Apache License 2.0](LICENSE).
