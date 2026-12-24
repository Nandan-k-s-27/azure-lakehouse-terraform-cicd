-- Opens the run log and returns the query to copy. Data Factory may retry it, so a second call is harmless.
CREATE OR ALTER PROCEDURE ctl.start_run
    @run_id           NVARCHAR(64),
    @source_object_id INT,
    @high_watermark   DATETIME2(3),
    @overlap_minutes  INT
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @from NVARCHAR(300), @landing NVARCHAR(400), @load_type VARCHAR(12),
            @column NVARCHAR(130), @low DATETIME2(3), @query NVARCHAR(MAX);

    SELECT @from      = CONCAT(QUOTENAME(source_schema), '.', QUOTENAME(source_table)),
           @landing   = CONCAT(landing_path, '/run_id=', @run_id),
           @load_type = load_type,
           @column    = QUOTENAME(watermark_column),
           @low       = CASE WHEN load_type = 'INCREMENTAL'
                             THEN DATEADD(MINUTE, -@overlap_minutes, watermark_value) END
    FROM ctl.source_object
    WHERE source_object_id = @source_object_id;

    IF @from IS NULL THROW 51000, 'UNKNOWN_OBJECT: no such row in ctl.source_object.', 1;

    -- The first load has no lower bound, and is the only one that can pick up rows without a watermark.
    SET @query = CONCAT('SELECT * FROM ', @from,
        CASE WHEN @load_type = 'INCREMENTAL' AND @low IS NULL
             THEN CONCAT(' WHERE ', @column, ' <= ''', CONVERT(VARCHAR(23), @high_watermark, 126),
                         ''' OR ', @column, ' IS NULL')
             WHEN @load_type = 'INCREMENTAL'
             THEN CONCAT(' WHERE ', @column, ' > ''', CONVERT(VARCHAR(23), @low, 126),
                         ''' AND ', @column, ' <= ''', CONVERT(VARCHAR(23), @high_watermark, 126), '''')
        END);

    BEGIN TRANSACTION;

    -- pl_ingest runs one at a time, so another open run for this object was cancelled or lost.
    UPDATE ctl.run_log
    SET status = 'Abandoned', ended_at = SYSUTCDATETIME()
    WHERE source_object_id = @source_object_id AND status = 'Running' AND run_id <> @run_id;

    DELETE FROM ctl.run_log WHERE run_id = @run_id AND source_object_id = @source_object_id;

    INSERT INTO ctl.run_log (run_id, source_object_id, started_at, low_watermark, high_watermark, status)
    VALUES (@run_id, @source_object_id, SYSUTCDATETIME(), @low, @high_watermark, 'Running');

    COMMIT;

    SELECT @query AS copy_query, @landing AS landing_folder;
END;
GO

-- Moves the watermark and closes the run log together, or does neither.
CREATE OR ALTER PROCEDURE ctl.complete_run
    @run_id           NVARCHAR(64),
    @source_object_id INT,
    @rows_read        BIGINT,
    @rows_written     BIGINT
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @status VARCHAR(12), @high DATETIME2(3);

    SELECT @status = status, @high = high_watermark
    FROM ctl.run_log
    WHERE run_id = @run_id AND source_object_id = @source_object_id;

    IF @status = 'Succeeded' RETURN; -- A retry after a lost connection.
    IF @status IS NULL OR @status <> 'Running' THROW 51002, 'RUN_NOT_OPEN: the run is not in progress.', 1;

    IF @rows_read IS NULL OR @rows_written IS NULL OR @rows_read <> @rows_written
    BEGIN
        UPDATE ctl.run_log SET rows_read = @rows_read, rows_written = @rows_written
        WHERE run_id = @run_id AND source_object_id = @source_object_id;

        -- monitoring/queries/row_mismatch.kql looks for this code.
        DECLARE @message NVARCHAR(400) = CONCAT('ROW_MISMATCH: read ', COALESCE(CONVERT(VARCHAR(20), @rows_read), 'NULL'),
                                                ', wrote ', COALESCE(CONVERT(VARCHAR(20), @rows_written), 'NULL'), '.');
        THROW 51001, @message, 1;
    END;

    BEGIN TRANSACTION;

    UPDATE ctl.source_object
    SET watermark_value = @high
    WHERE source_object_id = @source_object_id
      AND load_type = 'INCREMENTAL'
      AND (watermark_value IS NULL OR watermark_value < @high);

    UPDATE ctl.run_log
    SET status = 'Succeeded', ended_at = SYSUTCDATETIME(), rows_read = @rows_read, rows_written = @rows_written
    WHERE run_id = @run_id AND source_object_id = @source_object_id;

    COMMIT;
END;
GO

-- Records the error. It never touches the watermark, and never overwrites a success.
CREATE OR ALTER PROCEDURE ctl.fail_run
    @run_id           NVARCHAR(64),
    @source_object_id INT,
    @error_message    NVARCHAR(MAX)
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    -- The run may have failed before start_run could open the log.
    INSERT INTO ctl.run_log (run_id, source_object_id, started_at, status)
    SELECT @run_id, @source_object_id, SYSUTCDATETIME(), 'Running'
    WHERE NOT EXISTS (SELECT 1 FROM ctl.run_log WHERE run_id = @run_id AND source_object_id = @source_object_id);

    UPDATE ctl.run_log
    SET status = 'Failed', ended_at = SYSUTCDATETIME(), error_message = @error_message
    WHERE run_id = @run_id AND source_object_id = @source_object_id AND status = 'Running';
END;
GO

-- What Databricks needs to know about a run. Only objects that finished are listed, so nobody reads half a copy.
CREATE OR ALTER PROCEDURE ctl.get_manifest
    @run_id NVARCHAR(64)
AS
BEGIN
    SET NOCOUNT ON;

    SELECT l.run_id,
           LOWER(CONCAT(o.source_system, '_', o.source_table)) AS table_name,
           o.load_type,
           o.watermark_column,
           o.primary_keys,
           o.expected_schema,
           CONCAT(o.landing_path, '/run_id=', l.run_id)        AS landing_folder,
           l.rows_written,
           CONVERT(VARCHAR(23), l.high_watermark, 126)         AS high_watermark
    FROM ctl.run_log AS l
    JOIN ctl.source_object AS o ON o.source_object_id = l.source_object_id
    WHERE l.run_id = @run_id AND l.status = 'Succeeded';
END;
GO
