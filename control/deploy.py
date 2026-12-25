"""Create or update the control tables and the demo source. Safe to run again.

Azure:  python control/deploy.py --server <name>.database.windows.net --database lakehouse \
            --adf-identity id-adf-... --adf-client-id <guid>
Local:  set SQL_USER and SQL_PASSWORD, and leave out the identity options.
"""

import argparse
import os
import re
import sys
import time
import uuid
from pathlib import Path

import mssql_python

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = [
    "source/01_tables.sql",
    "source/02_generator.sql",
    "control/01_schema.sql",
    "control/02_procedures.sql",
    "control/03_seed.sql",
    "control/04_access.sql",
]


def connect(server: str, database: str, attempts: int = 8):
    """Connect with Entra ID, or with a SQL login when SQL_USER is set (local container only)."""
    parts = [f"Server={server}", f"Database={database}", "Encrypt=yes"]
    if os.environ.get("SQL_USER"):
        parts += [f"UID={os.environ['SQL_USER']}", f"PWD={os.environ['SQL_PASSWORD']}", "TrustServerCertificate=yes"]
    else:
        parts.append("Authentication=ActiveDirectoryDefault")
    for attempt in range(1, attempts + 1):
        try:
            return mssql_python.connect(";".join(parts), autocommit=True)
        except mssql_python.Error as error:
            # The free database pauses when idle, and needs up to a minute to wake.
            if attempt == attempts:
                raise
            print(f"Not ready ({str(error)[:120]}). Trying again.", file=sys.stderr)
            time.sleep(10)


def execute(connection, batch: str) -> None:
    """Run a batch to its end. The driver reports an error only when its statement's result is reached."""
    cursor = connection.cursor()
    cursor.execute(batch)
    while cursor.nextset():
        pass


def run_script(connection, path: Path) -> None:
    for batch in re.split(r"(?im)^\s*GO\s*$", path.read_text(encoding="utf-8")):
        if batch.strip():
            execute(connection, batch)


def grant_identity(connection, name: str, client_id: str) -> None:
    """Add the Data Factory identity by SID, which needs no Microsoft Graph permission on the server."""
    if not re.fullmatch(r"[A-Za-z0-9-]+", name):
        raise ValueError(f"Unexpected identity name: {name}")
    sid = "0x" + uuid.UUID(client_id).bytes_le.hex()
    execute(
        connection,
        f"""
        IF EXISTS (SELECT 1 FROM sys.database_principals WHERE name = '{name}' AND sid <> {sid}) DROP USER [{name}];
        IF DATABASE_PRINCIPAL_ID('{name}') IS NULL CREATE USER [{name}] WITH SID = {sid}, TYPE = E;
        ALTER ROLE ingest_runner ADD MEMBER [{name}];""",
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--adf-identity")
    parser.add_argument("--adf-client-id")
    args = parser.parse_args()
    if bool(args.adf_identity) != bool(args.adf_client_id):
        parser.error("--adf-identity and --adf-client-id go together")

    connection = connect(args.server, args.database)
    for script in SCRIPTS:
        run_script(connection, ROOT / script)
        print(f"Applied {script}")
    if args.adf_identity:
        grant_identity(connection, args.adf_identity, args.adf_client_id)
        print(f"Granted ingest_runner to {args.adf_identity}")


if __name__ == "__main__":
    main()
