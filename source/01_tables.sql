-- A generated shop. It has no quality constraints on purpose: catching bad rows is the platform's job.
IF SCHEMA_ID('shop') IS NULL EXEC ('CREATE SCHEMA shop');
GO
IF OBJECT_ID('shop.customer') IS NULL
CREATE TABLE shop.customer (
    customer_id INT           NOT NULL PRIMARY KEY,
    full_name   NVARCHAR(100) NOT NULL,
    email       NVARCHAR(200) NULL,
    city        NVARCHAR(50)  NULL,
    segment     VARCHAR(20)   NOT NULL,
    updated_at  DATETIME2(3)  NOT NULL INDEX ix_updated_at
);
IF OBJECT_ID('shop.product') IS NULL
CREATE TABLE shop.product (
    product_id   INT            NOT NULL PRIMARY KEY,
    product_name NVARCHAR(100)  NOT NULL,
    category     VARCHAR(30)    NOT NULL,
    list_price   DECIMAL(10, 2) NOT NULL
);
IF OBJECT_ID('shop.sales_order') IS NULL
CREATE TABLE shop.sales_order (
    order_id     INT          NOT NULL PRIMARY KEY,
    customer_id  INT          NOT NULL,
    order_status VARCHAR(12)  NOT NULL,
    ordered_at   DATETIME2(3) NOT NULL,
    updated_at   DATETIME2(3) NOT NULL INDEX ix_updated_at
);
IF OBJECT_ID('shop.order_line') IS NULL
CREATE TABLE shop.order_line (
    order_id    INT            NOT NULL,
    line_number INT            NOT NULL,
    product_id  INT            NOT NULL,
    quantity    INT            NOT NULL,
    unit_price  DECIMAL(10, 2) NOT NULL,
    updated_at  DATETIME2(3)   NOT NULL INDEX ix_updated_at,
    PRIMARY KEY (order_id, line_number)
);
IF OBJECT_ID('shop.store') IS NULL
CREATE TABLE shop.store (
    store_id   INT           NOT NULL PRIMARY KEY,
    store_name NVARCHAR(100) NOT NULL,
    city       NVARCHAR(50)  NOT NULL
);
IF OBJECT_ID('shop.product_return') IS NULL
CREATE TABLE shop.product_return (
    return_id   INT           NOT NULL PRIMARY KEY,
    order_id    INT           NOT NULL,
    line_number INT           NOT NULL,
    reason      NVARCHAR(100) NULL,
    updated_at  DATETIME2(3)  NOT NULL INDEX ix_updated_at
);
GO
