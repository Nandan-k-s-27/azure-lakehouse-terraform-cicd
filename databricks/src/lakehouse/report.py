"""Fails the job when a person should look, after all good data has already been published."""

from pyspark.sql import SparkSession

from lakehouse.bronze import manifests
from lakehouse.names import DRIFT, SILVER_LOG


class AttentionNeeded(Exception):
    pass


def check(spark: SparkSession, landing: str, job_run_id: str) -> None:
    unfinished = manifests(spark, landing).join(spark.table(SILVER_LOG), ["run_id", "table_name"], "left_anti")
    drift = spark.table(DRIFT).where(f"job_run_id = '{job_run_id}'")

    problems = [f"LOAD_UNFINISHED: {r.table_name}, run {r.run_id}" for r in unfinished.collect()]
    problems += [
        f"SCHEMA_DRIFT: {r.table_name}.{r.column_name} {r.issue}, expected {r.expected}, got {r.actual}"
        for r in drift.orderBy("table_name", "column_name").collect()
    ]
    if problems:
        raise AttentionNeeded("\n".join(problems))
    print("Every load is finished and matches its expected schema.")
