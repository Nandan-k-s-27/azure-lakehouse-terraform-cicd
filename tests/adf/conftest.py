import os
import sys
import uuid
from pathlib import Path

import mssql_python
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "control"), str(Path(__file__).parent)]
os.environ.setdefault("SQL_USER", "sa")
os.environ.setdefault("SQL_PASSWORD", "Local-only-1")
# Not "localhost": Windows tries IPv6 first, and waits 15 seconds on every connection.
SERVER = os.environ.get("SQL_SERVER", "127.0.0.1,14333")

import deploy  # noqa: E402
from local_adf import LocalDataFactory  # noqa: E402


class Platform:
    """The control database, the demo source and a Data Factory, all fresh for one test."""

    def __init__(self, connection, landing: Path):
        self.connection = connection
        self.landing = landing
        self.adf = LocalDataFactory(connection, landing)

    def sql(self, statement, *parameters):
        cursor = self.connection.cursor()
        cursor.execute(statement, list(parameters)) if parameters else cursor.execute(statement)
        return [tuple(row) for row in cursor.fetchall()] if cursor.description else []

    def script(self, path):
        deploy.run_script(self.connection, ROOT / path)

    def ingest(self, **parameters):
        """No lag, because the tests cannot wait five minutes for their own rows."""
        return self.adf.run("pl_ingest", **{"lag_minutes": 0, **parameters})

    def watermark(self, table):
        return self.sql("SELECT watermark_value FROM ctl.source_object WHERE source_table = ?", table)[0][0]

    def log(self, run, table):
        columns = "status, rows_read, rows_written, error_message, low_watermark, high_watermark"
        row = self.sql(
            f"SELECT {columns} FROM ctl.run_log AS l JOIN ctl.source_object AS o "
            "ON o.source_object_id = l.source_object_id WHERE l.run_id = ? AND o.source_table = ?",
            run.run_id,
            table,
        )[0]
        return dict(zip(columns.split(", "), row, strict=True))


# A pooled connection would keep a test database open while it is being dropped.
mssql_python.pooling(enabled=False)


@pytest.fixture(scope="session")
def master():
    connection = deploy.connect(SERVER, "master")
    yield connection
    connection.close()


@pytest.fixture
def platform(master, tmp_path):
    name = f"test_{uuid.uuid4().hex[:8]}"
    master.cursor().execute(f"CREATE DATABASE {name}; ALTER DATABASE {name} SET DELAYED_DURABILITY = FORCED")
    connection = deploy.connect(SERVER, name)
    try:
        for script in deploy.SCRIPTS:
            deploy.run_script(connection, ROOT / script)
        connection.cursor().execute("EXEC shop.simulate @orders = 60, @customers = 20, @products = 10")
        yield Platform(connection, tmp_path)
    finally:
        connection.close()
        master.cursor().execute(f"ALTER DATABASE {name} SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE {name}")
