-- What Data Factory may do here: run the procedures, read the control tables and read the demo source.
IF DATABASE_PRINCIPAL_ID('ingest_runner') IS NULL CREATE ROLE ingest_runner;
GO
GRANT EXECUTE, SELECT ON SCHEMA::ctl TO ingest_runner;
GRANT SELECT ON SCHEMA::shop TO ingest_runner;
GO
