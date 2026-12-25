IF SCHEMA_ID('ctl') IS NULL EXEC ('CREATE SCHEMA ctl');
GO

IF OBJECT_ID('ctl.source_object') IS NULL
CREATE TABLE ctl.source_object (
    source_object_id  INT IDENTITY(1, 1) PRIMARY KEY,
    source_system     NVARCHAR(50)  NOT NULL,
    source_schema     NVARCHAR(128) NOT NULL,
    source_table      NVARCHAR(128) NOT NULL,
    load_type         VARCHAR(12)   NOT NULL CHECK (load_type IN ('FULL', 'INCREMENTAL')),
    watermark_column  NVARCHAR(128) NULL,
    watermark_value   DATETIME2(3)  NULL,
    primary_keys      NVARCHAR(400) NOT NULL,
    landing_path      NVARCHAR(400) NOT NULL,
    -- JSON array of {name, type, nullable, check}. Types are Spark types; check is an optional Spark SQL rule.
    expected_schema   NVARCHAR(MAX) NOT NULL,
    -- How often this object should load. It is late after twice this long without a success.
    interval_minutes  INT           NOT NULL DEFAULT 1440,
    is_enabled        BIT           NOT NULL DEFAULT 1,
    created_at        DATETIME2(3)  NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT uq_source UNIQUE (source_system, source_schema, source_table),
    CONSTRAINT ck_watermark CHECK (load_type = 'FULL' OR watermark_column IS NOT NULL),
    CONSTRAINT ck_expected_schema CHECK (ISJSON(expected_schema) = 1)
);
GO

-- The name in Bronze and Silver. Two sources with one name, or one landing path, would overwrite each other.
IF COL_LENGTH('ctl.source_object', 'table_name') IS NULL
ALTER TABLE ctl.source_object ADD table_name AS LOWER(CONCAT(source_system, '_', source_table));
GO
IF INDEXPROPERTY(OBJECT_ID('ctl.source_object'), 'uq_table_name', 'IndexID') IS NULL
CREATE UNIQUE INDEX uq_table_name ON ctl.source_object (table_name);
IF INDEXPROPERTY(OBJECT_ID('ctl.source_object'), 'uq_landing_path', 'IndexID') IS NULL
CREATE UNIQUE INDEX uq_landing_path ON ctl.source_object (landing_path);
IF OBJECT_ID('ctl.ck_interval') IS NULL
ALTER TABLE ctl.source_object ADD CONSTRAINT ck_interval CHECK (interval_minutes > 0);
GO

IF OBJECT_ID('ctl.run_log') IS NULL
CREATE TABLE ctl.run_log (
    run_id            NVARCHAR(64) NOT NULL,
    source_object_id  INT          NOT NULL REFERENCES ctl.source_object (source_object_id),
    started_at        DATETIME2(3) NOT NULL,
    ended_at          DATETIME2(3) NULL,
    low_watermark     DATETIME2(3) NULL,
    high_watermark    DATETIME2(3) NULL,
    rows_read         BIGINT       NULL,
    rows_written      BIGINT       NULL,
    status            VARCHAR(12)  NOT NULL CHECK (status IN ('Running', 'Succeeded', 'Failed', 'Abandoned')),
    error_message     NVARCHAR(MAX) NULL,
    CONSTRAINT pk_run_log PRIMARY KEY (run_id, source_object_id)
);
GO

CREATE OR ALTER VIEW ctl.v_late_object AS
SELECT o.source_object_id,
       CONCAT(o.source_system, '.', o.source_schema, '.', o.source_table) AS object_name,
       o.interval_minutes,
       r.last_success_at
FROM ctl.source_object AS o
OUTER APPLY (
    SELECT MAX(l.ended_at) AS last_success_at
    FROM ctl.run_log AS l
    WHERE l.source_object_id = o.source_object_id AND l.status = 'Succeeded'
) AS r
WHERE o.is_enabled = 1
  -- An object that never loaded is measured from the day it was registered.
  AND COALESCE(r.last_success_at, o.created_at) < DATEADD(MINUTE, -2 * o.interval_minutes, SYSUTCDATETIME());
GO
