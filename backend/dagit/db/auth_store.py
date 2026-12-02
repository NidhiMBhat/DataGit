import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


def auth_database_path() -> str:
    configured_path = os.getenv("DATAGIT_AUTH_DB_PATH")
    if configured_path:
        return str(Path(configured_path).expanduser().resolve())
    return str(Path(__file__).resolve().parents[2] / ".datagit_auth.sqlite3")


class _SQLiteCursor:
    def __init__(self, cursor: sqlite3.Cursor):
        self._cursor = cursor

    def execute(self, query: str, parameters=()):
        self._cursor.execute(query.replace("%s", "?"), parameters or ())
        return self

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

    @property
    def rowcount(self) -> int:
        return self._cursor.rowcount


@contextmanager
def get_auth_db_cursor(commit: bool = False) -> Iterator[_SQLiteCursor]:
    path = auth_database_path()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON;")
    connection.execute("PRAGMA busy_timeout = 30000;")
    cursor = connection.cursor()
    try:
        if commit:
            connection.execute("BEGIN IMMEDIATE;")
        yield _SQLiteCursor(cursor)
        if commit:
            connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()
