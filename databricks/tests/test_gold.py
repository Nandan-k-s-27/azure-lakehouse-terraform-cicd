from datetime import date, datetime
from decimal import Decimal


def test_star_schema(lake):
    lake.spark.sql("""CREATE TABLE silver.shop_customer USING delta AS
        SELECT 1 AS customer_id, 'Asha' AS full_name, 'a@example.com' AS email, 'Pune' AS city, 'home' AS segment""")
    lake.spark.sql("""CREATE TABLE silver.shop_product USING delta AS
        SELECT 7 AS product_id, 'Lamp' AS product_name, 'office' AS category, 20.00BD AS list_price""")
    orders = [(10, 1, "placed", datetime(2026, 1, 30, 23, 59)), (11, 99, "shipped", datetime(2026, 2, 1))]
    lake.frame(orders, "order_id int, customer_id int, order_status string, ordered_at timestamp").write.format(
        "delta"
    ).saveAsTable("silver.shop_sales_order")
    # Order 12 has not arrived yet, and product 8 is unknown.
    lines = [(10, 1, 7, 2, Decimal("9.99")), (11, 1, 8, 1, Decimal("5")), (12, 1, 7, 1, Decimal("1"))]
    lake.frame(
        lines, "order_id int, line_number int, product_id int, quantity int, unit_price decimal(10,2)"
    ).write.format("delta").saveAsTable("silver.shop_order_line")

    lake.run("gold")
    lake.run("gold")  # A rebuild replaces, never adds.

    facts = lake.rows("""SELECT order_id, order_date, customer_id, product_id, order_status, amount
        FROM gold.fact_sales ORDER BY order_id""")
    assert facts == [
        (10, date(2026, 1, 30), 1, 7, "placed", Decimal("19.98")),
        (11, date(2026, 2, 1), -1, -1, "shipped", Decimal("5.00")),
        (12, None, -1, 7, "unknown", Decimal("1.00")),
    ]
    assert lake.rows("SELECT count(*), min(date), max(date) FROM gold.dim_date") == [
        (3, date(2026, 1, 30), date(2026, 2, 1))
    ]
    orphans = lake.rows("""SELECT count(*) FROM gold.fact_sales f
        LEFT ANTI JOIN gold.dim_customer c ON c.customer_id = f.customer_id""")
    assert orphans == [(0,)]
