"""SQLite database helper for DispatchEvo (reference — savepoint-reentrant & UTC normalization)."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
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


def normalize_utc(ts: str | None) -> str:
    """Normalize an ISO-8601 timestamp with explicit offset to canonical UTC string."""
    if ts is None:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not isinstance(ts, str) or not ts.strip():
        raise ValueError("Timestamp must be a non-empty ISO-8601 string")
    raw = ts.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        raise ValueError(f"Naive timestamp without timezone offset rejected: {ts}")
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def is_strict_int(val: object) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


class Database:
    """Thread-safe SQLite wrapper using WAL, BEGIN IMMEDIATE, and nested savepoints."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.lock = threading.RLock()
        self._tx_depth = 0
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
            depth = self._tx_depth
            if depth == 0:
                self.conn.execute("BEGIN IMMEDIATE;")
            else:
                self.conn.execute(f"SAVEPOINT sp_{depth};")
            self._tx_depth = depth + 1
            try:
                yield self.conn
                if depth == 0:
                    self.conn.execute("COMMIT;")
                else:
                    self.conn.execute(f"RELEASE SAVEPOINT sp_{depth};")
            except BaseException:
                if depth == 0:
                    self.conn.execute("ROLLBACK;")
                else:
                    self.conn.execute(f"ROLLBACK TO SAVEPOINT sp_{depth};")
                    self.conn.execute(f"RELEASE SAVEPOINT sp_{depth};")
                raise
            finally:
                self._tx_depth = depth

    def close(self) -> None:
        with self.lock:
            self.conn.close()
