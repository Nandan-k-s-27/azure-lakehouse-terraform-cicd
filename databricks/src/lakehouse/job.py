"""Entry point of the Databricks job. Each task runs one step."""

import argparse

from pyspark.sql import SparkSession

from lakehouse import bronze, gold, report, silver


def run(spark: SparkSession, step: str, landing: str, job_run_id: str) -> None:
    landing = landing.rstrip("/")
    match step:
        case "bronze":
            bronze.load(spark, landing)
        case "silver":
            silver.load(spark, job_run_id)
        case "gold":
            gold.build(spark)
        case "report":
            report.check(spark, landing, job_run_id)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["bronze", "silver", "gold", "report"])
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--landing", required=True, help="abfss:// address of the landing container")
    parser.add_argument("--job-run-id", required=True)
    args = parser.parse_args()

    spark = SparkSession.builder.getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    spark.catalog.setCurrentCatalog(args.catalog)
    run(spark, args.step, args.landing, args.job_run_id)
