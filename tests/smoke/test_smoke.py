"""One small batch from the source to Gold, then counts, freshness and access."""

import time
from datetime import timedelta

import pytest
from conftest import QueryFailed

BAD_LINES = 2


def one(connection, statement):
    cursor = connection.cursor()
    cursor.execute(statement)
    return cursor.fetchone()[0]


@pytest.fixture(scope="session")
def batch(source, factory, databricks, outputs):
    """Make some business happen in the source, then carry it through the whole platform."""
    is_new = one(source, "SELECT COUNT(*) FROM shop.sales_order") == 0
    people = "@customers = 200, @products = 50, " if is_new else ""
    source.cursor().execute(f"EXEC shop.simulate @orders = {1000 if is_new else 50}, {people}@bad_lines = {BAD_LINES}")

    # A new role assignment can take ten minutes to reach storage, so the first runs may be refused.
    deadline = time.monotonic() + 15 * 60
    # The generator has finished, so there is no late row to wait for.
    while (run := factory.run("pl_ingest", lag_minutes=0))["status"] != "Succeeded":
        assert time.monotonic() < deadline, f"pl_ingest: {run['message']}"
        time.sleep(60)

    # The new manifest may have started the job already. Then this run queues behind it, and finds nothing left to do.
    databricks.jobs.run_now(outputs["job_id"]).result(timeout=timedelta(minutes=30))
    return run["runId"]


def test_every_source_reached_silver(batch, source, engineer):
    cursor = source.cursor()
    cursor.execute("SELECT LOWER(CONCAT(source_system, '_', source_table)) FROM ctl.source_object WHERE is_enabled = 1")
    enabled = {name for (name,) in cursor.fetchall()}

    finished = {row[0] for row in engineer.query(f"SELECT table_name FROM silver._load_log WHERE run_id = '{batch}'")}

    assert finished == enabled


def test_gold_has_every_good_order_line_and_no_bad_one(batch, source, engineer):
    good = one(source, "SELECT COUNT(*) FROM shop.order_line WHERE quantity > 0")

    assert int(engineer.query("SELECT count(*) FROM gold.fact_sales")[0][0]) == good


def test_bad_rows_are_in_quarantine_with_a_reason(batch, engineer):
    rows = engineer.query(
        "SELECT array_join(reasons, '; ') FROM silver._quarantine "
        f"WHERE run_id = '{batch}' AND table_name = 'shop_order_line'"
    )

    assert len(rows) >= BAD_LINES  # The overlap can bring earlier bad rows along.
    assert all("quantity: failed quantity > 0" in reasons for (reasons,) in rows)


def test_data_is_fresh(batch, source, engineer):
    age = engineer.query("SELECT timestampdiff(MINUTE, max(finished_at), now()) FROM silver._load_log")[0][0]

    assert int(age) < 60
    assert one(source, "SELECT COUNT(*) FROM ctl.v_late_object") == 0


def test_a_reader_can_open_gold(batch, reader):
    assert int(reader.query("SELECT count(*) FROM gold.fact_sales")[0][0]) > 0


@pytest.mark.parametrize("table", ["bronze.shop_customer", "silver.shop_customer"])
def test_a_reader_is_refused_below_gold(batch, reader, table):
    # The code matters. A typing error in the table name would also fail, and prove nothing.
    with pytest.raises(QueryFailed, match="INSUFFICIENT_PERMISSIONS"):
        reader.query(f"SELECT * FROM {table} LIMIT 1")
