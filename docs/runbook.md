# Runbook

## First deployment

1. Push this repository to an Azure DevOps project.
2. Follow the header of `infra/bootstrap/bootstrap.sh`. It needs Owner on an empty subscription, rights to create
   app registrations and groups, and Databricks account admin.
   The first Databricks account admin is made by a Global Administrator who signs in to
   <https://accounts.azuredatabricks.net>.
3. Do the two things it prints at the end: install the Terraform extension, and request a hosted agent.
4. Start the pipeline. Dev deploys by itself. Prod waits for your approval.

On the first run, expect to fix a permission or two. A new role assignment can take ten minutes to work; the smoke
test retries for fifteen.

**If the first apply of the workspace stack says a group or service principal does not exist**, the new workspace
is not using the Databricks account that the bootstrap script wrote to. Compare `DATABRICKS_ACCOUNT_ID` with the
account that lists the workspace.

## A pipeline failed

Alert: `alert-pipeline-failed`. Start with the control database. It has the reason and the window:

```sql
SELECT TOP 20 o.source_table, l.status, l.started_at, l.rows_read, l.rows_written, l.low_watermark, l.error_message
FROM ctl.run_log AS l JOIN ctl.source_object AS o ON o.source_object_id = l.source_object_id
ORDER BY l.started_at DESC;
```

| Message contains | Cause | Do |
|---|---|---|
| `AuthorizationPermissionMismatch`, 403 | The factory lost its role on `landing` | Run the pipeline. The plan shows the missing role assignment |
| `Login failed for user '<token-identified principal>'` | The database user is gone or has an old id | Run `control/deploy.py`, or the pipeline |
| `Invalid object name`, `Invalid column name` | The source changed | Fix the control row, or set `is_enabled = 0` |
| `ROW_MISMATCH` | See below | |
| `RUN_NOT_OPEN` | Two runs overlapped | Nothing. The next run repeats the window |

Then run `pl_ingest` again. **Never move a watermark by hand to get past an error.** It has not moved, so the next
run repeats the same window, and Silver removes the repeats.

## Row mismatch

Alert: `alert-row-mismatch`. The copy wrote a different number of rows than it read. The watermark did not move and
the file is not in the manifest, so nothing downstream is wrong. Run `pl_ingest` again. If it happens twice, look at
the copy activity for skipped rows.

## A source is late

Alert: `alert-source-late`. Either an object has had no success for twice its `interval_minutes`, or
`pl_check_freshness` did not run for a day.

- `SELECT * FROM ctl.v_late_object` names the objects. Look for their last error, as above.
- No freshness runs: check that the triggers are started, and that the free database has not paused for the month.

## The Databricks job failed

You get an email from the job. Good data has already been published. Open the last failed task:

| Task | Message | Do |
|---|---|---|
| `bronze` | `the manifest promises ...` | The file changed after it was written. Run `pl_ingest` again. The old entry stays unfinished until landing expires, or until you delete `landing/manifests/<run_id>.json` |
| `bronze` | cannot merge types | A source column changed its type. See the next section |
| `silver` | `expected_schema does not describe ...` | The control row names a key or watermark column that its `expected_schema` leaves out. Correct the row and run `pl_ingest` again. The old entry stays unfinished until you delete its row from `bronze._load_log` and its manifest |
| `report` | `LOAD_UNFINISHED` | An earlier task failed for that table. Its message has the cause |
| `report` | `SCHEMA_DRIFT` | See the next section |

Starting the job again is always safe. It loads only what is unfinished.

## The source schema changed

`SCHEMA_DRIFT: shop_customer.loyalty_tier added, expected None, got string`

- **You want the column.** Add it to `expected_schema` in `control/03_seed.sql`, and update the live row, because the
  seed never changes existing rows. Silver adds the column on the next run. To fill it for old rows, set
  `watermark_value = NULL` for that object once; the next run reads the whole table.
- **You do not want it.** Ask the owner of the source, or expect one failed report per load. Bronze keeps it.
- **A type changed.** Decide which type is right, update `expected_schema`, and rename the Bronze table if it can no
  longer take the new type. The next run creates a new one.

## Rows in quarantine

```sql
SELECT table_name, reason, count(*) FROM silver._quarantine LATERAL VIEW explode(reasons) AS reason GROUP BY ALL;
```

Fix them in the source. The change moves `updated_at`, so the next run brings the good version. If the rule was
wrong, change `check` in the control row, then reload the object by setting `watermark_value = NULL`.

## Add a source

Insert one row in `ctl.source_object` and run `pl_ingest`. `<source_system>_<source_table>` and `landing_path` must be
unique, or two sources would overwrite each other; for a second schema, use another `source_system`. `control/demo_add_sources.sql` has two examples. Data
Factory needs `SELECT` on the source schema; for `shop` it already has it.

## Failure drills

| Drill | How | Expected | Covered by a local test |
|---|---|---|---|
| Copy fails halfway | Cancel `CopyRows` during a large copy | Watermark stays; the next run repeats the window | `test_drill_copy_fails_halfway` |
| Lose the storage role | Delete the factory's role assignment on `landing` | Alert within 20 minutes; the next plan restores it | No, needs Azure |
| New source column | `ALTER TABLE shop.customer ADD loyalty_tier VARCHAR(10)` | Landing succeeds, the report names the column | `test_drill_new_source_column_still_lands`, `test_drill_a_new_source_column_is_flagged_and_does_not_block` |
| Change by hand | Change the storage account in the portal | The next plan shows it | No, needs Azure |
| Recreate dev | Run `azure-lakehouse-destroy-dev`, then the main pipeline | Smoke test passes with no manual step | No, needs Azure |

## Run Terraform by hand

The pipeline and your laptop use the same script. After `az login`:

```bash
export STATE_ACCOUNT=... TF_VAR_subscription_id=... TF_VAR_alert_email=... TF_VAR_job_principal=... TF_VAR_smoke_principal=...
export TF_VAR_sql_admin_group='{"name":"sql-admins-lakehouse","object_id":"..."}'
export ARM_SUBSCRIPTION_ID=$TF_VAR_subscription_id DATABRICKS_AUTH_TYPE=azure-cli
pipelines/scripts/terraform.sh plan dev /tmp/plan
```

The values are in the `lakehouse` variable group in Azure DevOps.

## Raise a provider version

The build agents run Linux and accept only providers whose checksum is in the lock file. A lock file written on
Windows or macOS lacks them, and `validate` then fails on the agent. After changing a version, in each stack:

```bash
terraform providers lock -platform=linux_amd64 -platform=windows_amd64 -platform=darwin_arm64
```

## Remove everything

```bash
pipelines/scripts/terraform.sh destroy dev
pipelines/scripts/terraform.sh destroy prod
```

- In prod, `allow_destroy = false` refuses to drop schemas that still hold tables. That is on purpose. Set it to
  `true` in `infra/workspace/env/prod.tfvars` and apply that first.
- The prod Key Vault has purge protection. It stays as a deleted vault for 7 days and costs nothing.
- The state account, the deploy identity and the Databricks groups remain. The state account costs cents a month.
  Delete `rg-lakehouse-state` to be rid of it, but only after both environments are gone.
