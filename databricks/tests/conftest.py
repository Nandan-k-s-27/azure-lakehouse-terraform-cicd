import json
from pathlib import Path

import pytest
from delta import configure_spark_with_delta_pip
from lakehouse import job
from pyspark.sql import SparkSession
from pyspark.sql import functions as F


def url(path: Path) -> str:
    """Not Path.as_uri(), which escapes spaces and equal signs. Spark would take the escapes literally."""
    return f"file:///{path.as_posix().lstrip('/')}"


@pytest.fixture(scope="session")
def spark(tmp_path_factory):
    home = tmp_path_factory.mktemp("spark")
    builder = (
        SparkSession.builder.master("local[2]")
        # Tiny data and many small plans: starting up costs more than running, so compile less.
        .config("spark.driver.memory", "768m")
        .config("spark.driver.extraJavaOptions", "-XX:+UseSerialGC -XX:TieredStopAtLevel=1")
        .config("spark.sql.codegen.wholeStage", "false")
        .config("spark.sql.adaptive.enabled", "false")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.shuffle.partitions", "1")
        .config("spark.databricks.delta.snapshotPartitions", "1")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.warehouse.dir", url(home / "warehouse"))
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config("spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog")
    )
    session = configure_spark_with_delta_pip(builder).getOrCreate()
    session.sparkContext.setLogLevel("ERROR")
    yield session
    session.stop()


class Lake:
    """A landing folder that is filled the way Data Factory fills it, and three empty schemas."""

    def __init__(self, spark, landing: Path):
        self.spark = spark
        self.landing = landing
        self.runs = 0

    def land(self, table, schema, rows, expected, keys="id", watermark="updated_at", rows_written=None):
        """Land one run of one table and return its run id. watermark=None makes it a full load."""
        self.runs += 1
        run_id = f"run-{self.runs}"
        folder = f"shop/{table}/run_id={run_id}"
        self.frame(rows, schema).coalesce(1).write.parquet(url(self.landing / folder))
        entry = {
            "run_id": run_id,
            "table_name": table,
            "load_type": "INCREMENTAL" if watermark else "FULL",
            "primary_keys": keys,
            "expected_schema": json.dumps(expected),
            "landing_folder": folder,
            "rows_written": len(rows) if rows_written is None else rows_written,
            "high_watermark": f"2026-01-01T00:00:{self.runs:02}.000",
        }
        if watermark:  # Data Factory leaves empty values out of the JSON.
            entry["watermark_column"] = watermark
        (self.landing / "manifests").mkdir(exist_ok=True)
        (self.landing / "manifests" / f"{run_id}.json").write_text(json.dumps(entry), encoding="utf-8")
        return run_id

    def frame(self, rows, schema):
        """Python rows as a DataFrame. createDataFrame would start Python workers, which is slow on Windows."""
        names = [column.split()[0] for column in schema.replace("decimal(10,2)", "decimal").split(",")]
        text = json.dumps([dict(zip(names, row, strict=True)) for row in rows], default=str)
        return self.spark.range(1).select(F.inline(F.from_json(F.lit(text), f"array<struct<{schema}>>")))

    def run(self, *steps, job_run_id="job-1"):
        for step in steps:
            job.run(self.spark, step, url(self.landing), job_run_id)

    def rows(self, query):
        return [tuple(row) for row in self.spark.sql(query).collect()]


@pytest.fixture
def lake(spark, tmp_path):
    for layer in ("bronze", "silver", "gold"):
        spark.sql(f"DROP SCHEMA IF EXISTS {layer} CASCADE")
        spark.sql(f"CREATE SCHEMA {layer}")
    return Lake(spark, tmp_path)
