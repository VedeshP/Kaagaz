"""SQLite storage. One connection per call; fine for a single-process demo."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "govapi.db"
_db_path: Path | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS certificates (
    doctype TEXT NOT NULL,
    application_no TEXT NOT NULL,
    certificate_id TEXT NOT NULL,
    holder_name TEXT NOT NULL,
    data TEXT NOT NULL,
    issued_on TEXT NOT NULL,
    PRIMARY KEY (doctype, application_no, certificate_id)
);
CREATE TABLE IF NOT EXISTS services (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'draft',      -- draft | published
    version INTEGER NOT NULL,
    spec TEXT NOT NULL,                        -- latest version, JSON
    source_yaml TEXT,
    updated_at TEXT NOT NULL,
    published_at TEXT
);
CREATE TABLE IF NOT EXISTS service_versions (
    id TEXT NOT NULL,
    version INTEGER NOT NULL,
    spec TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (id, version)
);
CREATE TABLE IF NOT EXISTS applications (
    id TEXT PRIMARY KEY,
    service_id TEXT NOT NULL,
    applicant_name TEXT NOT NULL,
    payload TEXT NOT NULL,
    precheck TEXT,
    status TEXT NOT NULL,
    reason TEXT,
    officer TEXT,
    certificate TEXT,
    history TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS precheck_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    service_id TEXT NOT NULL,
    code TEXT NOT NULL,
    reason TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'error',
    session TEXT,
    created_at TEXT NOT NULL
);
"""

JSON_COLS = ("data", "spec", "payload", "precheck", "certificate", "history")


def configure(path: str | Path | None) -> None:
    """Point the store at another file (tests use a temp file)."""
    global _db_path
    _db_path = Path(path) if path else None


def db_path() -> Path:
    if _db_path:
        return _db_path
    return Path(os.getenv("GOVAPI_DB") or DEFAULT_DB)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect():
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init() -> None:
    with connect() as c:
        c.executescript(SCHEMA)


def row_to_dict(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    for col in JSON_COLS:
        if isinstance(d.get(col), str) and d[col]:
            d[col] = json.loads(d[col])
    return d


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False)
