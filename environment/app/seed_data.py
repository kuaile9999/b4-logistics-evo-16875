"""Deterministic synthetic seed fixtures for DispatchEvo (zero real carrier/PII data)."""
from __future__ import annotations

import json

from .db import Database


def seed_database(db: Database) -> None:
    hubs = [
        ("HUB-A", "North Origin Depot"),
        ("HUB-B", "Central Cross-Dock"),
        ("HUB-C", "Midwest Transfer Hub"),
        ("HUB-D", "East Cold Hub"),
        ("HUB-E", "Coast Final Station"),
    ]
    # Directed graph containing intentional cycles: B<->C and C->D->B
    edges = [
        ("HUB-A", "HUB-B", 400, 1),
        ("HUB-A", "HUB-C", 900, 0),
        ("HUB-B", "HUB-C", 300, 1),
        ("HUB-C", "HUB-B", 200, 1),
        ("HUB-B", "HUB-D", 700, 0),
        ("HUB-C", "HUB-D", 250, 1),
        ("HUB-D", "HUB-B", 150, 1),
        ("HUB-C", "HUB-E", 850, 1),
        ("HUB-D", "HUB-E", 300, 1),
    ]
    vehicles = [
        ("VEH-STD-1", 100, 0, 0, 0),
        ("VEH-COLD-1", 80, 0, 0, 1),
        ("VEH-HAZ-1", 60, 0, 1, 0),
        ("VEH-FULL-1", 50, 0, 1, 1),
    ]
    orders = [
        ("ORD-SEED-001", "HUB-A", "HUB-B", 20, 1500, "dispatched", json.dumps(["HUB-A", "HUB-B"]), 0, 0, None),
        ("ORD-SEED-002", "HUB-A", "HUB-E", 10, 2400, "dispatched", json.dumps(["HUB-A", "HUB-B", "HUB-C", "HUB-D", "HUB-E"]), 0, 0, None),
        ("ORD-SEED-003", "HUB-B", "HUB-D", 15, 1100, "dispatched", json.dumps(["HUB-B", "HUB-C", "HUB-D"]), 0, 1, None),
        ("ORD-SEED-004", "HUB-C", "HUB-E", 12, 950, "dispatched", json.dumps(["HUB-C", "HUB-D", "HUB-E"]), 0, 0, None),
    ]
    with db.transaction() as conn:
        conn.executemany("INSERT OR IGNORE INTO hubs (id, name) VALUES (?, ?)", hubs)
        conn.executemany("INSERT OR IGNORE INTO hub_edges (src, dst, cost_cents, cold_supported) VALUES (?, ?, ?, ?)", edges)
        conn.executemany(
            "INSERT OR IGNORE INTO vehicles (id, capacity_kg, reserved_kg, hazmat_ok, cold_ok) VALUES (?, ?, ?, ?, ?)",
            vehicles,
        )
        conn.executemany(
            "INSERT OR IGNORE INTO orders (id, origin, destination, weight_kg, fee_cents, status, route_path_json, hazmat, requires_cold, due_at_utc) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            orders,
        )
