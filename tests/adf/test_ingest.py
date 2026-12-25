"""The generic pipeline against a real SQL Server, including the failure drills in docs/runbook.md."""

import json

import pyarrow.parquet as pq
import pytest
from local_adf import ActivityError

SOURCES = {"customer", "product", "sales_order", "order_line"}


def landed(platform, run, table):
    return pq.read_table(platform.landing / "shop" / table / f"run_id={run.run_id}" / "data.parquet")


def manifest(platform, run):
    text = (platform.landing / "manifests" / f"{run.run_id}.json").read_text()
    return {entry["table_name"]: entry for entry in map(json.loads, text.splitlines())}


def test_first_load_copies_every_enabled_source(platform):
    run = platform.ingest()

    assert run.status == "Succeeded", run.error
    assert set(manifest(platform, run)) == {f"shop_{t}" for t in SOURCES}
    for table in SOURCES:
        expected = platform.sql(f"SELECT COUNT(*) FROM shop.{table}")[0][0]
        assert landed(platform, run, table).num_rows == expected == platform.log(run, table)["rows_written"]
    assert platform.watermark("customer") == platform.log(run, "customer")["high_watermark"]
    assert platform.watermark("product") is None  # A full load has no watermark.


def test_second_load_copies_only_the_window(platform):
    platform.sql("UPDATE shop.customer SET updated_at = '2026-01-01'")
    platform.ingest()
    platform.sql("UPDATE shop.customer SET city = 'Agra', updated_at = SYSUTCDATETIME() WHERE customer_id = 7")

    run = platform.ingest()

    assert landed(platform, run, "customer").column("customer_id").to_pylist() == [7]
    assert landed(platform, run, "product").num_rows == 10


def test_a_row_that_commits_late_is_still_picked_up(platform):
    platform.ingest()
    platform.sql(
        "INSERT INTO shop.customer VALUES (900, 'Late', NULL, NULL, 'consumer', DATEADD(MINUTE, -3, SYSUTCDATETIME()))"
    )

    run = platform.ingest()

    assert 900 in landed(platform, run, "customer").column("customer_id").to_pylist()


def test_rows_newer_than_the_high_watermark_wait_for_the_next_run(platform):
    platform.sql("UPDATE shop.customer SET updated_at = '2026-01-01'")
    platform.sql("UPDATE shop.customer SET updated_at = SYSUTCDATETIME() WHERE customer_id = 7")

    first = platform.ingest(lag_minutes=5)
    second = platform.ingest(lag_minutes=0)

    assert 7 not in landed(platform, first, "customer").column("customer_id").to_pylist()
    assert landed(platform, second, "customer").column("customer_id").to_pylist() == [7]


def test_drill_copy_fails_halfway(platform):
    platform.ingest()
    before = platform.watermark("order_line")
    platform.sql("EXEC shop.simulate @orders = 20")

    def fail_for_order_line(output, target):
        if "order_line" in str(target):
            raise ActivityError("Connection lost")
        return output

    platform.adf.faults["CopyRows"] = fail_for_order_line
    failed = platform.ingest()
    platform.adf.faults.clear()

    assert failed.status == "Failed"
    log = platform.log(failed, "order_line")
    assert (log["status"], log["error_message"]) == ("Failed", "Connection lost")
    assert platform.watermark("order_line") == before
    # The other sources still loaded and were published. The broken one was not.
    assert set(manifest(platform, failed)) == {"shop_customer", "shop_product", "shop_sales_order"}

    recovered = platform.ingest()

    assert recovered.status == "Succeeded"
    assert platform.log(recovered, "order_line")["low_watermark"] == log["low_watermark"]
    new_orders = platform.sql("SELECT COUNT(*) FROM shop.order_line WHERE order_id > 60")[0][0]
    landed_orders = landed(platform, recovered, "order_line").column("order_id").to_pylist()
    assert sum(order > 60 for order in landed_orders) == new_orders > 0


def test_drill_row_mismatch_does_not_move_the_watermark(platform):
    platform.adf.faults["CopyRows"] = lambda output, target: {**output, "rowsCopied": output["rowsCopied"] - 1}

    run = platform.ingest()

    assert run.status == "Failed"
    log = platform.log(run, "customer")
    assert log["status"] == "Failed"
    assert "ROW_MISMATCH" in log["error_message"]  # monitoring/queries/row_mismatch.kql depends on this code.
    assert log["rows_read"] == log["rows_written"] + 1
    assert platform.watermark("customer") is None


def test_a_new_source_is_a_row(platform):
    platform.ingest()
    platform.script("control/demo_add_sources.sql")

    run = platform.ingest()

    assert run.status == "Succeeded", run.error
    assert set(manifest(platform, run)) == {f"shop_{t}" for t in SOURCES | {"store", "product_return"}}


def test_drill_new_source_column_still_lands(platform):
    platform.sql("ALTER TABLE shop.customer ADD loyalty_tier VARCHAR(10) NOT NULL DEFAULT 'silver'")

    run = platform.ingest()

    assert run.status == "Succeeded", run.error
    assert "loyalty_tier" in landed(platform, run, "customer").column_names


def test_disabled_sources_are_left_out(platform):
    platform.sql("UPDATE ctl.source_object SET is_enabled = 0 WHERE source_table = 'product'")

    assert "shop_product" not in manifest(platform, platform.ingest())


def test_freshness_check_names_the_late_source(platform):
    platform.ingest()
    assert platform.adf.run("pl_check_freshness").status == "Succeeded"

    platform.sql("UPDATE ctl.run_log SET ended_at = DATEADD(DAY, -3, ended_at) WHERE source_object_id = 1")
    late = platform.adf.run("pl_check_freshness")

    assert late.status == "Failed"
    assert late.error == "SOURCE_LATE: shop.shop.customer"


def test_procedures_can_be_retried(platform):
    start = "EXEC ctl.start_run @run_id = 'r1', @source_object_id = 1, @high_watermark = '2026-06-01', @overlap_minutes = 10"
    complete = "EXEC ctl.complete_run @run_id = 'r1', @source_object_id = 1, @rows_read = 5, @rows_written = 5"
    assert platform.sql(start) == platform.sql(start)
    platform.sql(complete)
    platform.sql(complete)
    platform.sql("EXEC ctl.fail_run @run_id = 'r1', @source_object_id = 1, @error_message = 'late report'")

    assert platform.sql("SELECT status, error_message FROM ctl.run_log") == [("Succeeded", None)]


def test_a_cancelled_run_is_closed_by_the_next(platform):
    platform.sql(
        "EXEC ctl.start_run @run_id = 'cancelled', @source_object_id = 1, @high_watermark = '2026-06-01', @overlap_minutes = 10"
    )
    platform.ingest()

    assert platform.sql("SELECT status FROM ctl.run_log WHERE run_id = 'cancelled'") == [("Abandoned",)]


def test_an_older_run_never_moves_the_watermark_back(platform):
    platform.ingest()
    newest = platform.watermark("customer")
    platform.ingest(lag_minutes=30)

    assert platform.watermark("customer") == newest


def test_data_factory_can_run_the_procedures_but_not_edit_the_tables(platform):
    platform.sql("CREATE USER factory WITHOUT LOGIN; ALTER ROLE ingest_runner ADD MEMBER factory")

    platform.sql("EXECUTE AS USER = 'factory'")
    try:
        assert platform.ingest().status == "Succeeded"
        with pytest.raises(Exception, match="permission was denied"):
            platform.sql("UPDATE ctl.source_object SET watermark_value = NULL")
    finally:
        platform.sql("REVERT")


def test_redeploying_keeps_watermarks_and_adds_no_rows(platform):
    import deploy

    platform.ingest()
    before = platform.watermark("customer")
    for script in deploy.SCRIPTS:
        platform.script(script)

    assert platform.watermark("customer") == before
    assert platform.sql("SELECT COUNT(*) FROM ctl.source_object") == [(4,)]


SPARK_TYPES = {"int32": "int", "string": "string", "timestamp[us]": "timestamp", "decimal128(10, 2)": "decimal(10,2)"}


def test_the_control_rows_promise_what_the_source_delivers(platform):
    """A mismatch here would be reported as schema drift on the very first run."""
    platform.script("control/demo_add_sources.sql")
    run = platform.ingest()

    for name, entry in manifest(platform, run).items():
        promised = {column["name"]: column["type"] for column in json.loads(entry["expected_schema"])}
        delivered = landed(platform, run, name.removeprefix("shop_")).schema
        assert {field.name: SPARK_TYPES[str(field.type)] for field in delivered} == promised, name
        assert set(entry["primary_keys"].split(",")) <= promised.keys()


ADD_SOURCE = """INSERT INTO ctl.source_object
    (source_system, source_schema, source_table, load_type, primary_keys, landing_path, expected_schema, interval_minutes)
    VALUES (?, ?, ?, 'FULL', 'id', ?, '[]', ?)"""


@pytest.mark.parametrize(
    ("row", "rule"),
    [
        (("shop", "crm", "customer", "crm/customer", 60), "uq_table_name"),  # Both would be silver.shop_customer.
        (("crm", "crm", "lead", "shop/customer", 60), "uq_landing_path"),  # Both would write the same file.
        (("crm", "crm", "lead", "crm/lead", 0), "ck_interval"),  # It would always be late.
    ],
)
def test_control_rows_that_would_collide_are_refused(platform, row, rule):
    with pytest.raises(Exception, match=rule):
        platform.sql(ADD_SOURCE, *row)


def test_freshness_check_can_name_very_many_late_sources(platform):
    platform.sql("""INSERT INTO ctl.source_object (source_system, source_schema, source_table, load_type, primary_keys,
            landing_path, expected_schema, created_at)
        SELECT 'crm', 'crm', CONCAT(REPLICATE('x', 100), value), 'FULL', 'id', CONCAT('crm/', value), '[]', '2020-01-01'
        FROM GENERATE_SERIES(1, 100)""")

    late = platform.adf.run("pl_check_freshness")

    assert late.error.startswith("SOURCE_LATE: ")
    assert late.error.count("crm.crm.") == 100


def test_a_deployment_script_cannot_fail_in_silence(platform, tmp_path):
    import deploy

    (tmp_path / "bad.sql").write_text("SELECT 1 AS fine; THROW 50000, 'the second statement failed', 1;")

    with pytest.raises(Exception, match="the second statement failed"):
        deploy.run_script(platform.connection, tmp_path / "bad.sql")


def test_the_data_factory_user_follows_a_recreated_identity(platform):
    import deploy

    for client_id in ("11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"):
        deploy.grant_identity(platform.connection, "id-adf-test", client_id)
        deploy.grant_identity(platform.connection, "id-adf-test", client_id)

        members = platform.sql("""SELECT CONVERT(UNIQUEIDENTIFIER, u.sid) FROM sys.database_role_members AS m
            JOIN sys.database_principals AS u ON u.principal_id = m.member_principal_id
            WHERE m.role_principal_id = DATABASE_PRINCIPAL_ID('ingest_runner')""")
        assert [str(sid).lower() for (sid,) in members] == [client_id]
