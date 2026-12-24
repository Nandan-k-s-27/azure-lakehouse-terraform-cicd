# Cost

List prices for Central India in USD, from the Azure Retail Prices API on 23 December 2026. **Nothing here has been
measured yet**; the last table is for real numbers.

| Item | Price | How this project uses it |
|---|---|---|
| Databricks serverless jobs | $0.47 per DBU, machine included | One job run per ingest. Nothing runs in between |
| Serverless SQL warehouse | Not in the price list above; check your region | 2X-Small, stops after 5 idle minutes |
| Data Factory activity runs | $1 per 1,000 | About 5 per source and run |
| Data Factory copy | $0.25 per DIU-hour | 2 DIU, the smallest |
| Log Analytics | 5 GB a month free, then $3.22 per GB | A few MB a day, capped at 1 GB a day |
| Azure SQL | Free allowance: 100,000 vCore seconds and 32 GB a month | Pauses at the limit instead of billing |
| Storage | Cents | Landing files are deleted after 30 days |

## What keeps it small

- A budget for the whole subscription is created first, by the bootstrap script. Each environment has its own too.
  Both warn at 50%, 80% and 100%.
- There is no cluster to forget. All compute is serverless and stops by itself.
- `pipelines/destroy-dev.yml` removes dev every night.
- Triggers are off in dev. The free database would otherwise be woken all day.

Prod keeps running after a demo. Remove it with `pipelines/scripts/terraform.sh destroy prod`; the
[runbook](runbook.md#remove-everything) has the whole sequence. Look at Cost Analysis the morning after the first
full run.

A budget only warns. It does not stop anything, and its data is several hours old.

## Results to record

| Measure | Value | Date |
|---|---|---|
| Time from empty subscription to passing smoke test | | |
| Time to add a new source (minutes, lines of code) | | |
| Rows and GB per run, end-to-end duration | | |
| Detection time for a failed pipeline | | |
| Cost of one full demo run | | |
| Monthly cost if left running | | |
