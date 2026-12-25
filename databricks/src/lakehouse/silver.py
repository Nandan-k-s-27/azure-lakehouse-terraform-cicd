"""Bronze to Silver: typed, checked and one row per key. Driven by expected_schema, with no code per table."""

import json
from dataclasses import asdict, dataclass, replace

from pyspark.sql import Column, DataFrame, Row, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.window import Window

from lakehouse.names import BRONZE_LOG, DRIFT, QUARANTINE, SILVER_LOG, for_each_entry, identifier


@dataclass(frozen=True)
class Expected:
    """One column of expected_schema in ctl.source_object."""

    name: str
    type: str
    nullable: bool = True
    check: str | None = None


@dataclass(frozen=True)
class Drift:
    """One difference between expected_schema and what landed."""

    column_name: str
    issue: str
    expected: str | None
    actual: str | None


def create_tables(spark: SparkSession) -> None:
    spark.sql(f"""CREATE TABLE IF NOT EXISTS {SILVER_LOG} (run_id string, table_name string, rows_read long,
        rows_rejected long, job_run_id string, finished_at timestamp) USING delta""")
    spark.sql(f"""CREATE TABLE IF NOT EXISTS {QUARANTINE} (run_id string, table_name string, reasons array<string>,
        source_row string, quarantined_at timestamp) USING delta""")
    spark.sql(f"""CREATE TABLE IF NOT EXISTS {DRIFT} (run_id string, table_name string, column_name string,
        issue string, expected string, actual string, job_run_id string, found_at timestamp) USING delta""")


def load(spark: SparkSession, job_run_id: str) -> None:
    create_tables(spark)
    waiting = (
        spark.table(BRONZE_LOG)
        .join(spark.table(SILVER_LOG), ["run_id", "table_name"], "left_anti")
        .orderBy("high_watermark", "run_id", "table_name")
        .collect()
    )
    for_each_entry(waiting, lambda entry: _load_entry(spark, entry, job_run_id))


def _load_entry(spark: SparkSession, entry: Row, job_run_id: str) -> None:
    table = identifier(entry.table_name)
    keys = [identifier(key.strip()) for key in entry.primary_keys.split(",")]
    expected = read_contract(entry, keys)

    # Every write below replaces what an earlier attempt at this run left behind. When there is nothing to
    # write, there is nothing to replace either, because the same input always gives the same result.
    drift = find_drift(expected, json.loads(entry.landed_columns))
    empty = entry.load_type == "FULL" and entry.rows_written == 0
    if empty:
        drift.append(Drift("*", "empty_full_load", "rows", "no rows"))
    if drift:
        found = _rows(
            spark, [asdict(d) for d in drift], "column_name string, issue string, expected string, actual string"
        )
        _replace_run(
            found.withColumns({"job_run_id": F.lit(job_run_id), "found_at": F.current_timestamp()}), DRIFT, entry
        )

    landed = spark.table(f"bronze.{table}").where(F.col("_run_id") == entry.run_id)
    checked = check_rows(landed, expected)
    rejected = checked.where(F.size("_reasons") > 0)
    rejected_count = rejected.count()
    if rejected_count:
        kept = rejected.select(F.col("_reasons").alias("reasons"), F.col("_source_row").alias("source_row"))
        _replace_run(kept.withColumn("quarantined_at", F.current_timestamp()), QUARANTINE, entry)

    # An empty full load is more likely a broken source than a shop that sold everything. Keep the rows.
    if not empty:
        _create_or_widen(spark, f"silver.{table}", expected)
        _merge(spark, f"silver.{table}", checked, expected, keys, entry)

    counts = _rows(
        spark,
        [{"rows_read": entry.rows_written, "rows_rejected": rejected_count}],
        "rows_read long, rows_rejected long",
    )
    _replace_run(
        counts.withColumns({"job_run_id": F.lit(job_run_id), "finished_at": F.current_timestamp()}), SILVER_LOG, entry
    )


def read_contract(entry: Row, keys: list[str]) -> list[Expected]:
    """expected_schema, with every key column required: a row without a key matches nothing, so it would pile up."""
    expected = [Expected(**column) for column in json.loads(entry.expected_schema)]
    names = {identifier(column.name).lower() for column in expected}
    needed = keys + ([entry.watermark_column] if entry.load_type == "INCREMENTAL" else [])
    if absent := [name for name in needed if name.lower() not in names]:
        raise ValueError(f"expected_schema does not describe {', '.join(absent)}")
    key_names = {key.lower() for key in keys}
    return [replace(c, nullable=False) if c.name.lower() in key_names else c for c in expected]


def _plain(kind: str) -> str:
    """One spelling per type, so that DECIMAL(10, 2) in a control row is not reported as drift."""
    kind = "".join(kind.lower().split())
    return {"integer": "int", "long": "bigint"}.get(kind, kind)


def find_drift(expected: list[Expected], landed: dict[str, str]) -> list[Drift]:
    """Compare the promise in the control table with what arrived. Names are compared without case, as SQL does."""
    wanted = {c.name.lower(): c for c in expected}
    arrived = {name.lower(): kind for name, kind in landed.items()}
    added = [Drift(name, "added", None, kind) for name, kind in arrived.items() if name not in wanted]
    missing = [Drift(name, "missing", c.type, None) for name, c in wanted.items() if name not in arrived]
    changed = [
        Drift(name, "type_changed", c.type, arrived[name])
        for name, c in wanted.items()
        if name in arrived and _plain(arrived[name]) != _plain(c.type)
    ]
    return added + missing + changed


def check_rows(landed: DataFrame, expected: list[Expected]) -> DataFrame:
    """Typed columns, plus _reasons (empty for a good row) and _source_row (the row as it arrived)."""
    present = {name.lower() for name in landed.columns}

    def raw(column: Expected) -> Column:
        return F.col(f"_raw.{column.name}") if column.name.lower() in present else F.lit(None).cast("string")

    source_columns = [name for name in landed.columns if name not in ("_run_id", "_loaded_at")]
    typed = landed.select(F.struct(*source_columns).alias("_raw")).select(
        "_raw", *[raw(c).try_cast(c.type).alias(c.name) for c in expected]
    )

    reasons = []
    for c in expected:
        reasons.append(F.when(raw(c).isNotNull() & F.col(c.name).isNull(), F.lit(f"{c.name}: not a valid {c.type}")))
        if not c.nullable:
            reasons.append(F.when(raw(c).isNull(), F.lit(f"{c.name}: required")))
        if c.check:
            reasons.append(F.when(~F.expr(c.check), F.lit(f"{c.name}: failed {c.check}")))
    # to_json leaves nulls out, which is fine: a missing field reads as null.
    return typed.select(
        *[c.name for c in expected],
        F.array_compact(F.array(*reasons)).alias("_reasons"),
        F.to_json("_raw").alias("_source_row"),
    )


def _create_or_widen(spark: SparkSession, table: str, expected: list[Expected]) -> None:
    columns = ", ".join([f"{c.name} {c.type}" for c in expected] + ["_run_id string", "_updated_at timestamp"])
    spark.sql(f"CREATE TABLE IF NOT EXISTS {table} ({columns}) USING delta")
    existing = {name.lower() for name in spark.table(table).columns}
    if new := [f"{c.name} {c.type}" for c in expected if c.name.lower() not in existing]:
        spark.sql(f"ALTER TABLE {table} ADD COLUMNS ({', '.join(new)})")


def _merge(
    spark: SparkSession, table: str, checked: DataFrame, expected: list[Expected], keys: list[str], entry: Row
) -> None:
    watermark = identifier(entry.watermark_column) if entry.load_type == "INCREMENTAL" else None

    # Rejected rows stay in the merge source. Without them, a full load would delete the last good
    # version of a row that is still in the source but broken today.
    newest = [F.size("_reasons") > 0, *([F.col(watermark).desc_nulls_last()] if watermark else [])]
    source = (
        checked.withColumn("_position", F.row_number().over(Window.partitionBy(*keys).orderBy(*newest)))
        .where("_position = 1")
        .withColumns({"_ok": F.size("_reasons") == 0, "_run_id": F.lit(entry.run_id), "_updated_at": F.now()})
        .drop("_position", "_reasons", "_source_row")
    )
    source.createOrReplaceTempView("merge_source")

    # A full load deletes what it no longer contains. When a key cannot be read, nobody knows which row it was,
    # and a renamed key column would empty the whole table. Then nothing is deleted until the source is fixed.
    delete = entry.load_type == "FULL"
    if delete and not checked.where(" OR ".join(f"{key} IS NULL" for key in keys)).isEmpty():
        print(f"{entry.table_name}: some rows have no usable key, so nothing is deleted")
        delete = False

    names = [c.name for c in expected] + ["_run_id", "_updated_at"]
    # Overlapping windows bring the same row twice, and a replay brings an old one.
    not_older = f"AND (t.{watermark} IS NULL OR s.{watermark} >= t.{watermark})" if watermark else ""
    spark.sql(f"""
        MERGE INTO {table} AS t USING merge_source AS s
        ON {" AND ".join(f"t.{key} = s.{key}" for key in keys)}
        WHEN MATCHED AND s._ok {not_older} THEN UPDATE SET {", ".join(f"{n} = s.{n}" for n in names)}
        WHEN NOT MATCHED AND s._ok THEN INSERT ({", ".join(names)}) VALUES ({", ".join(f"s.{n}" for n in names)})
        {"WHEN NOT MATCHED BY SOURCE THEN DELETE" if delete else ""}""")


def _rows(spark: SparkSession, rows: list[dict], fields: str) -> DataFrame:
    """A few Python values as a DataFrame, without the cost of starting a Python worker."""
    return spark.range(1).select(F.inline(F.from_json(F.lit(json.dumps(rows)), f"array<struct<{fields}>>")))


def _same_run(entry: Row) -> str:
    return f"run_id = '{entry.run_id}' AND table_name = '{entry.table_name}'"


def _replace_run(frame: DataFrame, table: str, entry: Row) -> None:
    """Write one run's rows, replacing any that an earlier attempt left behind."""
    columns = frame.sparkSession.table(table).columns
    (
        frame.withColumns({"run_id": F.lit(entry.run_id), "table_name": F.lit(entry.table_name)})
        .select(*columns)
        .write.format("delta")
        .mode("overwrite")
        .option("replaceWhere", _same_run(entry))
        .saveAsTable(table)
    )
