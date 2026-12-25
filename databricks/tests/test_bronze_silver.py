from datetime import datetime

import pytest
from lakehouse.names import LoadError, identifier
from lakehouse.report import AttentionNeeded
from lakehouse.silver import Drift, Expected, find_drift

SCHEMA = "id int, city string, amount decimal(10,2), updated_at timestamp_ntz"
EXPECTED = [
    {"name": "id", "type": "int", "nullable": False},
    {"name": "city", "type": "string", "nullable": True},
    {"name": "amount", "type": "decimal(10,2)", "nullable": False, "check": "amount >= 0"},
    {"name": "updated_at", "type": "timestamp", "nullable": False},
]


def at(minute):
    return datetime(2026, 1, 1, 10, minute)


def row(key, city, amount, minute):
    from decimal import Decimal

    return (key, city, None if amount is None else Decimal(amount), at(minute))


def cities(lake, table="shop_t"):
    return dict(lake.rows(f"SELECT id, city FROM silver.{table}"))


def test_newest_version_wins_and_history_stays_in_bronze(lake):
    lake.land("shop_t", SCHEMA, [row(1, "Pune", 5, 1), row(2, "Kochi", 5, 1)], EXPECTED)
    lake.land("shop_t", SCHEMA, [row(1, "Surat", 5, 2)], EXPECTED)

    lake.run("bronze", "silver", "report")

    assert cities(lake) == {1: "Surat", 2: "Kochi"}
    assert lake.rows("SELECT count(*) FROM bronze.shop_t") == [(3,)]
    assert lake.rows("SELECT CAST(updated_at AS timestamp_ntz) FROM silver.shop_t WHERE id = 1") == [(at(2),)]


def test_an_overlapping_window_changes_nothing(lake):
    lake.land("shop_t", SCHEMA, [row(1, "Surat", 5, 5)], EXPECTED)
    lake.land("shop_t", SCHEMA, [row(1, "Pune", 5, 2)], EXPECTED)  # An older version, read again.

    lake.run("bronze", "silver")

    assert cities(lake) == {1: "Surat"}


def test_running_again_is_harmless(lake):
    lake.land("shop_t", SCHEMA, [row(1, "Pune", 5, 1), row(2, "Kochi", -1, 1)], EXPECTED)
    lake.run("bronze", "silver")
    # The worst moment to be killed: the data is written, the log is not.
    lake.spark.sql("DELETE FROM bronze._load_log")
    lake.spark.sql("DELETE FROM silver._load_log")

    lake.run("bronze", "silver")

    assert lake.rows("SELECT count(*) FROM bronze.shop_t") == [(2,)]
    assert cities(lake) == {1: "Pune"}
    assert lake.rows("SELECT count(*) FROM silver._quarantine") == [(1,)]


def test_bad_rows_are_quarantined_with_reasons(lake):
    run = lake.land("shop_t", SCHEMA, [row(1, "Pune", 5, 1), row(2, "Kochi", -1, 1), row(3, "Agra", None, 1)], EXPECTED)

    lake.run("bronze", "silver", "report")  # Bad rows alone do not fail the job.

    assert cities(lake) == {1: "Pune"}
    quarantined = lake.rows("SELECT get_json_object(source_row, '$.id'), reasons FROM silver._quarantine ORDER BY 1")
    assert quarantined == [("2", ["amount: failed amount >= 0"]), ("3", ["amount: required"])]
    assert lake.rows("SELECT run_id, rows_read, rows_rejected FROM silver._load_log") == [(run, 3, 2)]


def test_a_full_load_removes_deleted_rows_but_keeps_the_last_good_version_of_a_broken_one(lake):
    lake.land(
        "shop_t", SCHEMA, [row(1, "Pune", 5, 1), row(2, "Kochi", 5, 1), row(3, "Agra", 5, 1)], EXPECTED, watermark=None
    )
    lake.land("shop_t", SCHEMA, [row(1, "Surat", 5, 1), row(2, "Kochi", -1, 1)], EXPECTED, watermark=None)

    lake.run("bronze", "silver")

    assert cities(lake) == {1: "Surat", 2: "Kochi"}


@pytest.mark.parametrize(
    ("schema", "rows"),
    [("key int, city string", [(1, "Surat")]), ("id int, city string", [(1, "Pune"), (None, "Kochi")])],
    ids=["key column renamed", "one key lost"],
)
def test_a_full_load_without_usable_keys_deletes_nothing(lake, schema, rows):
    lake.land("shop_t", "id int, city string", [(1, "Pune"), (2, "Kochi")], EXPECTED[:2], watermark=None)
    lake.land("shop_t", schema, rows, EXPECTED[:2], watermark=None)

    lake.run("bronze", "silver")

    assert cities(lake) == {1: "Pune", 2: "Kochi"}
    assert lake.rows("SELECT reasons FROM silver._quarantine") == [(["id: required"],)]


def test_a_row_without_a_key_is_quarantined_even_if_the_contract_allows_it(lake):
    relaxed = [{**EXPECTED[0], "nullable": True}, *EXPECTED[1:]]
    for minute in (1, 2):
        lake.land("shop_t", SCHEMA, [row(1, "Pune", 5, minute), row(None, "Agra", 5, minute)], relaxed)

    lake.run("bronze", "silver")

    assert cities(lake) == {1: "Pune"}
    assert lake.rows("SELECT DISTINCT reasons FROM silver._quarantine") == [(["id: required"],)]


def test_a_contract_that_forgets_the_key_is_named_in_the_error(lake):
    lake.land("shop_t", SCHEMA, [row(1, "Pune", 5, 1)], EXPECTED[1:])
    lake.run("bronze")

    with pytest.raises(LoadError, match="expected_schema does not describe id"):
        lake.run("silver")


def test_another_spelling_of_a_type_is_not_drift():
    expected = [Expected("a", "DECIMAL(10, 2)"), Expected("b", "integer"), Expected("c", "int")]

    assert find_drift(expected, {"a": "decimal(10,2)", "b": "int", "c": "bigint"}) == [
        Drift("c", "type_changed", "int", "bigint")
    ]


def test_an_empty_full_load_is_reported_and_deletes_nothing(lake):
    lake.land("shop_t", SCHEMA, [row(1, "Pune", 5, 1)], EXPECTED, watermark=None)
    lake.land("shop_t", SCHEMA, [], EXPECTED, watermark=None)

    lake.run("bronze", "silver")

    assert cities(lake) == {1: "Pune"}
    with pytest.raises(AttentionNeeded, match="empty_full_load"):
        lake.run("report")


def test_drill_a_new_source_column_is_flagged_and_does_not_block(lake):
    wider = SCHEMA + ", tier string"
    lake.land("shop_t", SCHEMA, [row(1, "Pune", 5, 1)], EXPECTED)
    lake.land("shop_t", wider, [(*row(2, "Kochi", 5, 2), "gold")], EXPECTED)

    lake.run("bronze", "silver")

    assert cities(lake) == {1: "Pune", 2: "Kochi"}
    assert lake.rows("SELECT tier FROM bronze.shop_t WHERE id = 2") == [("gold",)]
    with pytest.raises(AttentionNeeded, match=r"SCHEMA_DRIFT: shop_t\.tier added"):
        lake.run("report")
    lake.run("report", job_run_id="job-2")  # Said once per load, not for ever.

    # Accepting the column is a change to the control row.
    accepted = [*EXPECTED, {"name": "tier", "type": "string", "nullable": True}]
    lake.land("shop_t", wider, [(*row(3, "Agra", 5, 3), "silver")], accepted)
    lake.run("bronze", "silver", "report", job_run_id="job-3")
    assert lake.rows("SELECT id, tier FROM silver.shop_t ORDER BY id") == [(1, None), (2, None), (3, "silver")]


def test_missing_and_retyped_columns_are_flagged(lake):
    lake.land(
        "shop_t", "id int, amount string, updated_at timestamp_ntz", [(1, "7.5", at(1)), (2, "n/a", at(1))], EXPECTED
    )

    lake.run("bronze", "silver")

    assert cities(lake) == {1: None}
    assert lake.rows("SELECT column_name, issue, actual FROM silver._schema_drift ORDER BY 1") == [
        ("amount", "type_changed", "string"),
        ("city", "missing", None),
    ]
    assert lake.rows("SELECT reasons FROM silver._quarantine") == [(["amount: not a valid decimal(10,2)"],)]


def test_one_broken_source_does_not_hold_back_the_others(lake):
    lake.land("shop_a", SCHEMA, [row(1, "Pune", 5, 1)], EXPECTED, rows_written=2)
    lake.land("shop_b", SCHEMA, [row(1, "Kochi", 5, 1)], EXPECTED)

    with pytest.raises(LoadError, match="shop_a.*promises 2 rows, but 1 landed"):
        lake.run("bronze")
    lake.run("silver")

    assert cities(lake, "shop_b") == {1: "Kochi"}
    with pytest.raises(AttentionNeeded, match="LOAD_UNFINISHED: shop_a"):
        lake.run("report")


def test_composite_keys(lake):
    schema = "order_id int, line int, updated_at timestamp_ntz"
    expected = [{"name": n, "type": "int", "nullable": False} for n in ("order_id", "line")]
    expected.append({"name": "updated_at", "type": "timestamp", "nullable": False})
    lake.land("shop_l", schema, [(1, 1, at(1)), (1, 2, at(1))], expected, keys="order_id, line")
    lake.land("shop_l", schema, [(1, 2, at(2)), (2, 1, at(2))], expected, keys="order_id, line")

    lake.run("bronze", "silver")

    assert lake.rows("SELECT order_id, line FROM silver.shop_l ORDER BY 1, 2") == [(1, 1), (1, 2), (2, 1)]


@pytest.mark.parametrize("name", ["a; DROP TABLE x", "a.b", "_load_log", "", "a b", "a\n"])
def test_names_from_the_control_table_cannot_carry_sql(name):
    with pytest.raises(ValueError):
        identifier(name)
