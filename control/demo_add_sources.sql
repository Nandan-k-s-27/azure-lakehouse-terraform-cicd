-- The demo: two new sources, and the only change is these two rows.
INSERT INTO ctl.source_object
    (source_system, source_schema, source_table, load_type, watermark_column, primary_keys, landing_path, expected_schema)
VALUES
    ('shop', 'shop', 'store', 'FULL', NULL, 'store_id', 'shop/store', N'[
        {"name": "store_id", "type": "int", "nullable": false},
        {"name": "store_name", "type": "string", "nullable": false},
        {"name": "city", "type": "string", "nullable": false}]'),
    ('shop', 'shop', 'product_return', 'INCREMENTAL', 'updated_at', 'return_id', 'shop/product_return', N'[
        {"name": "return_id", "type": "int", "nullable": false},
        {"name": "order_id", "type": "int", "nullable": false},
        {"name": "line_number", "type": "int", "nullable": false},
        {"name": "reason", "type": "string", "nullable": true},
        {"name": "updated_at", "type": "timestamp", "nullable": false}]');
GO
