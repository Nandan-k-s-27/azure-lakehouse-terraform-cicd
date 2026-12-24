"""Silver to Gold: a star schema for sales, rebuilt in full. See docs/adr/0005-gold-is-rebuilt.md."""

from pyspark.sql import SparkSession

# Every fact points at a dimension row. -1 is "not known yet", for a row that arrived before its parent
# or whose parent is in quarantine.
TABLES = {
    "dim_customer": """
        SELECT customer_id, full_name, email, city, segment FROM silver.shop_customer
        UNION ALL SELECT -1, 'Unknown', NULL, NULL, 'unknown'""",
    "dim_product": """
        SELECT product_id, product_name, category, list_price FROM silver.shop_product
        UNION ALL SELECT -1, 'Unknown', 'unknown', NULL""",
    "dim_date": """
        SELECT date, year(date) AS year, quarter(date) AS quarter, month(date) AS month,
               date_format(date, 'MMMM') AS month_name, weekday(date) + 1 AS iso_weekday
        FROM (SELECT explode(sequence(to_date(min(ordered_at)), to_date(max(ordered_at)))) AS date
              FROM silver.shop_sales_order)""",
    "fact_sales": """
        SELECT l.order_id, l.line_number,
               to_date(o.ordered_at)               AS order_date,
               coalesce(c.customer_id, -1)         AS customer_id,
               coalesce(p.product_id, -1)          AS product_id,
               coalesce(o.order_status, 'unknown') AS order_status,
               l.quantity, l.unit_price,
               CAST(l.quantity * l.unit_price AS DECIMAL(18, 2)) AS amount
        FROM silver.shop_order_line AS l
        LEFT JOIN silver.shop_sales_order AS o ON o.order_id = l.order_id
        LEFT JOIN silver.shop_customer AS c ON c.customer_id = o.customer_id
        LEFT JOIN silver.shop_product AS p ON p.product_id = l.product_id""",
}


def build(spark: SparkSession) -> None:
    for name, query in TABLES.items():
        spark.sql(f"CREATE OR REPLACE TABLE gold.{name} USING DELTA AS {query}")
        print(f"gold.{name} rebuilt")
