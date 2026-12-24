-- Adds missing rows only. Existing rows, and above all their watermarks, are left alone.
INSERT INTO ctl.source_object
    (source_system, source_schema, source_table, load_type, watermark_column, primary_keys, landing_path, expected_schema)
SELECT v.source_system, v.source_schema, v.source_table, v.load_type, v.watermark_column, v.primary_keys,
       v.landing_path, v.expected_schema
FROM (VALUES
    ('shop', 'shop', 'customer', 'INCREMENTAL', 'updated_at', 'customer_id', 'shop/customer', N'[
        {"name": "customer_id", "type": "int", "nullable": false},
        {"name": "full_name", "type": "string", "nullable": false},
        {"name": "email", "type": "string", "nullable": true, "check": "email LIKE ''%_@_%''"},
        {"name": "city", "type": "string", "nullable": true},
        {"name": "segment", "type": "string", "nullable": false},
        {"name": "updated_at", "type": "timestamp", "nullable": false}]'),
    ('shop', 'shop', 'product', 'FULL', NULL, 'product_id', 'shop/product', N'[
        {"name": "product_id", "type": "int", "nullable": false},
        {"name": "product_name", "type": "string", "nullable": false},
        {"name": "category", "type": "string", "nullable": false},
        {"name": "list_price", "type": "decimal(10,2)", "nullable": false, "check": "list_price >= 0"}]'),
    ('shop', 'shop', 'sales_order', 'INCREMENTAL', 'updated_at', 'order_id', 'shop/sales_order', N'[
        {"name": "order_id", "type": "int", "nullable": false},
        {"name": "customer_id", "type": "int", "nullable": false},
        {"name": "order_status", "type": "string", "nullable": false, "check": "order_status IN (''placed'', ''shipped'', ''cancelled'')"},
        {"name": "ordered_at", "type": "timestamp", "nullable": false},
        {"name": "updated_at", "type": "timestamp", "nullable": false}]'),
    ('shop', 'shop', 'order_line', 'INCREMENTAL', 'updated_at', 'order_id,line_number', 'shop/order_line', N'[
        {"name": "order_id", "type": "int", "nullable": false},
        {"name": "line_number", "type": "int", "nullable": false},
        {"name": "product_id", "type": "int", "nullable": false},
        {"name": "quantity", "type": "int", "nullable": false, "check": "quantity > 0"},
        {"name": "unit_price", "type": "decimal(10,2)", "nullable": false, "check": "unit_price >= 0"},
        {"name": "updated_at", "type": "timestamp", "nullable": false}]')
) AS v (source_system, source_schema, source_table, load_type, watermark_column, primary_keys, landing_path, expected_schema)
WHERE NOT EXISTS (
    SELECT 1 FROM ctl.source_object AS o
    WHERE o.source_system = v.source_system AND o.source_schema = v.source_schema AND o.source_table = v.source_table
);
GO
