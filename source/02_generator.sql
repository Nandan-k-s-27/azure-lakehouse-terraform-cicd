-- Repeatable pseudo-random number from 0 to @buckets - 1.
CREATE OR ALTER FUNCTION shop.pick(@id INT, @salt VARCHAR(20), @buckets INT)
RETURNS INT
AS
BEGIN
    RETURN CONVERT(INT, CONVERT(BIGINT, CONVERT(BINARY(4), HASHBYTES('SHA2_256', CONCAT(@salt, ':', @id)))) % @buckets);
END;
GO

-- Adds new business and changes some of the old. The first call fills an empty shop.
CREATE OR ALTER PROCEDURE shop.simulate
    @orders    INT,
    @customers INT = 0,
    @products  INT = 0,
    @bad_lines INT = 0
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @now DATETIME2(3) = SYSUTCDATETIME(),
            @c INT = (SELECT COALESCE(MAX(customer_id), 0) FROM shop.customer),
            @p INT = (SELECT COALESCE(MAX(product_id), 0) FROM shop.product),
            @o INT = (SELECT COALESCE(MAX(order_id), 0) FROM shop.sales_order);
    IF @c + @customers = 0 OR @p + @products = 0 THROW 51010, 'The first call needs customers and products.', 1;

    BEGIN TRANSACTION;

    -- Changes to existing rows: customers move, orders ship.
    IF @o > 0
    BEGIN
        UPDATE shop.customer
        SET city = CHOOSE(shop.pick(customer_id + @o, 'move', 6) + 1, 'Mysuru', 'Pune', 'Kochi', 'Jaipur', 'Surat', 'Indore'),
            updated_at = @now
        WHERE shop.pick(customer_id + @o, 'moves', 50) = 0;

        UPDATE TOP (@orders) shop.sales_order SET order_status = 'shipped', updated_at = @now WHERE order_status = 'placed';
    END;

    INSERT INTO shop.customer (customer_id, full_name, email, city, segment, updated_at)
    SELECT @c + value, CONCAT('Customer ', @c + value), CONCAT('customer', @c + value, '@example.com'),
           CHOOSE(shop.pick(@c + value, 'city', 6) + 1, 'Mysuru', 'Pune', 'Kochi', 'Jaipur', 'Surat', 'Indore'),
           CHOOSE(shop.pick(@c + value, 'segment', 3) + 1, 'consumer', 'business', 'education'), @now
    FROM GENERATE_SERIES(1, @customers) WHERE @customers > 0;

    INSERT INTO shop.product (product_id, product_name, category, list_price)
    SELECT @p + value, CONCAT('Product ', @p + value),
           CHOOSE(shop.pick(@p + value, 'category', 4) + 1, 'kitchen', 'garden', 'office', 'travel'),
           (shop.pick(@p + value, 'price', 50000) + 1000) / 100.0
    FROM GENERATE_SERIES(1, @products) WHERE @products > 0;

    INSERT INTO shop.sales_order (order_id, customer_id, order_status, ordered_at, updated_at)
    SELECT @o + value, shop.pick(@o + value, 'customer', @c + @customers) + 1, 'placed',
           DATEADD(MINUTE, -shop.pick(@o + value, 'when', CASE WHEN @o = 0 THEN 259200 ELSE 60 END), @now), @now
    FROM GENERATE_SERIES(1, @orders) WHERE @orders > 0;

    -- One to four lines an order. The first @bad_lines orders get a quantity of zero on line one.
    INSERT INTO shop.order_line (order_id, line_number, product_id, quantity, unit_price, updated_at)
    SELECT s.order_id, n.value, p.product_id,
           CASE WHEN n.value = 1 AND s.order_id <= @o + @bad_lines THEN 0
                ELSE shop.pick(s.order_id * 4 + n.value, 'quantity', 5) + 1 END,
           p.list_price, @now
    FROM shop.sales_order AS s
    CROSS JOIN GENERATE_SERIES(1, 4) AS n
    JOIN shop.product AS p ON p.product_id = shop.pick(s.order_id * 4 + n.value, 'product', @p + @products) + 1
    WHERE s.order_id > @o AND n.value <= shop.pick(s.order_id, 'lines', 4) + 1;

    INSERT INTO shop.product_return (return_id, order_id, line_number, reason, updated_at)
    SELECT order_id, order_id, 1, CHOOSE(shop.pick(order_id, 'reason', 3) + 1, 'damaged', 'late', NULL), @now
    FROM shop.sales_order WHERE order_id > @o AND shop.pick(order_id, 'returned', 20) = 0;

    IF NOT EXISTS (SELECT 1 FROM shop.store)
        INSERT INTO shop.store VALUES (1, 'Lake Road', 'Mysuru'), (2, 'Fort Street', 'Kochi'), (3, 'Station Square', 'Pune');

    COMMIT;
END;
GO
