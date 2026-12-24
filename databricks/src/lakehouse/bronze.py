"""Landing to Bronze: every row as it arrived, plus the run that brought it."""

import json

from pyspark.sql import Row, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import TimestampNTZType

from lakehouse.names import BRONZE_LOG, for_each_entry, identifier

MANIFEST = """run_id string, table_name string, load_type string, watermark_column string, primary_keys string,
    expected_schema string, landing_folder string, rows_written long, high_watermark string"""


def create_tables(spark: SparkSession) -> None:
    spark.sql(
        f"CREATE TABLE IF NOT EXISTS {BRONZE_LOG} ({MANIFEST}, landed_columns string, loaded_at timestamp) USING delta"
    )


def manifests(spark: SparkSession, landing: str):
    """One row per object that Data Factory finished. Landing keeps 30 days, so this stays small."""
    return spark.read.schema(MANIFEST).option("mode", "FAILFAST").json(f"{landing}/manifests")


def load(spark: SparkSession, landing: str) -> None:
    create_tables(spark)
    waiting = (
        manifests(spark, landing)
        .join(spark.table(BRONZE_LOG), ["run_id", "table_name"], "left_anti")
        .orderBy("high_watermark", "run_id", "table_name")
        .collect()
    )
    for_each_entry(waiting, lambda entry: _load_entry(spark, landing, entry))


def _load_entry(spark: SparkSession, landing: str, entry: Row) -> None:
    table = f"bronze.{identifier(entry.table_name)}"
    landed = spark.read.parquet(f"{landing}/{entry.landing_folder}")
    # The source stores UTC without saying so, and the session time zone is UTC.
    local_times = [f.name for f in landed.schema if isinstance(f.dataType, TimestampNTZType)]
    landed = landed.withColumns({name: F.col(name).cast("timestamp") for name in local_times})

    rows = landed.count()
    if rows != entry.rows_written:
        raise ValueError(f"the manifest promises {entry.rows_written} rows, but {rows} landed")

    # Replacing the run's own rows makes a retry harmless.
    (
        landed.withColumns({"_run_id": F.lit(entry.run_id), "_loaded_at": F.current_timestamp()})
        .write.format("delta")
        .mode("overwrite")
        .option("replaceWhere", f"_run_id = '{entry.run_id}'")
        .option("mergeSchema", "true")
        .saveAsTable(table)
    )

    # Bronze keeps the columns of every run it has seen, so remember what this one really had.
    columns = json.dumps({f.name: f.dataType.simpleString() for f in landed.schema})
    logged = manifests(spark, landing).where(f"run_id = '{entry.run_id}' AND table_name = '{entry.table_name}'")
    logged = logged.withColumns({"landed_columns": F.lit(columns), "loaded_at": F.current_timestamp()})
    logged.write.format("delta").mode("append").saveAsTable(BRONZE_LOG)
