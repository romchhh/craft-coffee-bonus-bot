"""Shared SQLite connection for the project (avoids database is locked)."""
from __future__ import annotations

import sqlite3
import threading

import config

_lock = threading.Lock()
_conn: sqlite3.Connection | None = None


def get_connection() -> sqlite3.Connection:
    global _conn
    if _conn is not None:
        return _conn
    with _lock:
        if _conn is None:
            _conn = sqlite3.connect(str(config.DB_PATH), check_same_thread=False)
            _conn.row_factory = sqlite3.Row
            _conn.execute("PRAGMA journal_mode=WAL")
            _conn.execute("PRAGMA synchronous=NORMAL")
            _conn.execute("PRAGMA busy_timeout=10000")
            _conn.execute("PRAGMA foreign_keys=ON")
        return _conn


def reset_connection_for_tests() -> None:
    """Close the singleton so tests can point config.DB_PATH at a temp file."""
    global _conn
    with _lock:
        if _conn is not None:
            try:
                _conn.close()
            except Exception:
                pass
            _conn = None
