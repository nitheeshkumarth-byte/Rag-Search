"""One-time import of records from a previous demo database."""

from contextlib import closing
import json
import sqlite3


def read_legacy_records(path):
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as database:
            row = database.execute("SELECT data FROM state WHERE id = 1").fetchone()
        if row is None:
            raise ValueError("the state row is missing")
        records = json.loads(row[0])["collections"]
        if not isinstance(records, dict):
            raise ValueError("collections must be an object")
        return records
    except (sqlite3.Error, ValueError, KeyError, TypeError) as error:
        raise ValueError(f"Cannot import legacy records from {path}: {error}") from None
