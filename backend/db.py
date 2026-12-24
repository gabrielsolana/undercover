"""The UnderCover database: SQLite, with nested fields stored as JSON text."""

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends

DEFAULT_PATH = Path(__file__).parent / "undercover.db"
JSON_COLUMNS = {
    "items",
    "documents",
    "add_ons",
    "trip",
    "travelers",
    "address",
    "previous_claims",
    "evidence",
}

SCHEMA = """
DROP TABLE IF EXISTS attempts;
DROP TABLE IF EXISTS work_items;
DROP TABLE IF EXISTS runs;
DROP TABLE IF EXISTS steps;
DROP TABLE IF EXISTS claims;
DROP TABLE IF EXISTS policies;
DROP TABLE IF EXISTS customers;
DROP TABLE IF EXISTS handlers;

CREATE TABLE customers (
    customer_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    phone TEXT NOT NULL,
    date_of_birth TEXT NOT NULL,
    address TEXT NOT NULL,
    customer_since TEXT NOT NULL,
    previous_claims TEXT NOT NULL
);

CREATE TABLE policies (
    policy_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    plan TEXT NOT NULL,
    add_ons TEXT NOT NULL,
    purchased_on TEXT NOT NULL,
    sold_through TEXT NOT NULL,
    trip TEXT NOT NULL,
    travelers TEXT NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE handlers (
    handler_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    role TEXT NOT NULL,
    email TEXT NOT NULL,
    can_approve_over_limit INTEGER NOT NULL
);

CREATE TABLE claims (
    claim_id TEXT PRIMARY KEY,
    policy_id TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    claim_type TEXT NOT NULL,
    submitted_on TEXT NOT NULL,
    incident_date TEXT NOT NULL,
    incident_location TEXT NOT NULL,
    summary TEXT NOT NULL,
    story TEXT NOT NULL,
    items TEXT NOT NULL,
    amount_claimed REAL NOT NULL,
    documents TEXT NOT NULL,
    status TEXT NOT NULL,
    decision TEXT,
    payout REAL,
    reason TEXT,
    policy_section TEXT,
    decided_at TEXT,
    paid_amount REAL,
    paid_at TEXT,
    signed_off_by TEXT,
    signed_off_at TEXT
);

CREATE TABLE steps (
    step_id INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


HARNESS_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    eligible TEXT NOT NULL,
    target INTEGER NOT NULL,
    lease_until REAL NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_run ON runs(state) WHERE state = 'active';
CREATE TABLE IF NOT EXISTS work_items (
    run_id TEXT NOT NULL,
    claim_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'to_do',
    attempts INTEGER NOT NULL DEFAULT 0,
    outcome TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (run_id, claim_id)
);
CREATE TABLE IF NOT EXISTS attempts (
    attempt_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    claim_id TEXT NOT NULL,
    state TEXT NOT NULL,
    outcome TEXT NOT NULL DEFAULT ''
);
"""


def init_harness(db: sqlite3.Connection) -> None:
    """Add harness storage without replacing pilot records."""
    db.executescript(HARNESS_SCHEMA)
    with transaction(db):
        claims = {row["name"] for row in db.execute("PRAGMA table_info(claims)")}
        if "attention" not in claims:
            db.execute("ALTER TABLE claims ADD COLUMN attention TEXT")
        if "calculation" not in claims:
            db.execute("ALTER TABLE claims ADD COLUMN calculation TEXT")
        if "manual_version" not in claims:
            db.execute("ALTER TABLE claims ADD COLUMN manual_version TEXT")
        steps = {row["name"] for row in db.execute("PRAGMA table_info(steps)")}
        if "attempt_id" not in steps:
            db.execute("ALTER TABLE steps ADD COLUMN attempt_id TEXT")
        if "evidence" not in steps:
            db.execute("ALTER TABLE steps ADD COLUMN evidence TEXT")


@contextmanager
def transaction(db: sqlite3.Connection) -> Iterator[None]:
    """Serialize a read-modify-write and roll back if it fails."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        yield


def database_path() -> Path:
    """Return the database file in DATABASE_PATH, or backend/undercover.db."""
    return Path(os.getenv("DATABASE_PATH") or DEFAULT_PATH)


def connect() -> sqlite3.Connection:
    """Open the database, with rows that read like dicts."""
    db = sqlite3.connect(database_path(), check_same_thread=False)
    db.row_factory = sqlite3.Row
    return db


def get_db() -> Iterator[sqlite3.Connection]:
    """Give a request its own connection, closed when the request ends."""
    db = connect()
    try:
        yield db
    finally:
        db.close()


Db = Annotated[sqlite3.Connection, Depends(get_db)]


def encode(record: dict[str, Any]) -> dict[str, Any]:
    """Turn a record's nested fields into JSON text for storage."""
    return {
        key: json.dumps(value) if key in JSON_COLUMNS else value
        for key, value in record.items()
    }


def decode(row: sqlite3.Row) -> dict[str, Any]:
    """Turn a stored row back into a record with its nested fields."""
    return {
        key: json.loads(value) if key in JSON_COLUMNS and value is not None else value
        for key, value in dict(row).items()
    }
