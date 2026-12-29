"""SQLite database helper for DispatchEvo (baseline v1)."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from typing import Iterator

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS hubs (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hub_edges (
    src TEXT NOT NULL,
    dst TEXT NOT NULL,
    cost_cents INTEGER NOT NULL,
    cold_supported INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (src, dst)
);

CREATE TABLE IF NOT EXISTS vehicles (
    id TEXT PRIMARY KEY,
    capacity_kg INTEGER NOT NULL,
    reserved_kg INTEGER NOT NULL DEFAULT 0,
    hazmat_ok INTEGER NOT NULL DEFAULT 0,
    cold_ok INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    origin TEXT NOT NULL,
    destination TEXT NOT NULL,
    weight_kg INTEGER NOT NULL,
    fee_cents INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'dispatched',
    route_path_json TEXT NOT NULL,
    hazmat INTEGER NOT NULL DEFAULT 0,
    requires_cold INTEGER NOT NULL DEFAULT 0,
    due_at_utc TEXT
);

CREATE TABLE IF NOT EXISTS order_legs (
    id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    vehicle_id TEXT NOT NULL,
    weight_kg INTEGER NOT NULL,
    fee_cents INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    path_json TEXT NOT NULL,
    FOREIGN KEY (order_id) REFERENCES orders(id)
);

CREATE TABLE IF NOT EXISTS temp_readings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL,
    temp_deci_c INTEGER NOT NULL,
    recorded_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settlement_hooks (
    id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    net_payout_cents INTEGER NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    settled_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_events (
    seq INTEGER PRIMARY KEY,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL,
    event_type TEXT NOT NULL,
    actor TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at_utc TEXT NOT NULL
);
"""


class Database:
    """Thread-safe SQLite wrapper using WAL and BEGIN IMMEDIATE transactions."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL;")
            self.conn.execute("PRAGMA foreign_keys=ON;")
            self.conn.execute("PRAGMA busy_timeout=5000;")
            self.conn.executescript(SCHEMA_SQL)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE;")
            try:
                yield self.conn
                self.conn.execute("COMMIT;")
            except BaseException:
                self.conn.execute("ROLLBACK;")
                raise

    def close(self) -> None:
        with self.lock:
            self.conn.close()
