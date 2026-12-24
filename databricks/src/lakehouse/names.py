"""Tables the job keeps for itself. They start with an underscore, which no source table can."""

import re

BRONZE_LOG = "bronze._load_log"
SILVER_LOG = "silver._load_log"
DRIFT = "silver._schema_drift"
QUARANTINE = "silver._quarantine"

_IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


def identifier(name: str) -> str:
    """Names come from the control tables and end up in SQL, so only plain ones are allowed."""
    if not _IDENTIFIER.fullmatch(name):
        raise ValueError(f"Not a plain identifier: {name!r}")
    return name


class LoadError(Exception):
    """One or more sources failed. The others were still loaded."""


def for_each_entry(entries, load) -> None:
    """Load every entry, then report the failures together, so one bad source does not hold back the rest."""
    failures, broken = [], set()
    for entry in entries:
        if entry.table_name in broken:
            continue  # A later run of a failed table must wait, or it would be applied out of order.
        try:
            load(entry)
            print(f"{entry.table_name}: run {entry.run_id} done")
        except Exception as error:
            broken.add(entry.table_name)
            failures.append(f"{entry.table_name}, run {entry.run_id}: {error}")
    if failures:
        raise LoadError("\n".join(failures))
