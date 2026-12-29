"""Order intake & dispatch service (baseline v1 — legacy single-depot dispatch only)."""
from __future__ import annotations

import json
import uuid

from .db import Database
from .fleet_pool import FleetPoolService
from .route_graph import RouteGraphService


class OrderIntakeService:
    def __init__(self, db: Database, routes: RouteGraphService, fleet: FleetPoolService) -> None:
        self.db = db
        self.routes = routes
        self.fleet = fleet

    def dispatch_v1(
        self,
        origin: str,
        destination: str,
        weight_kg: int,
        fee_cents: int,
        order_id: str | None = None,
    ) -> dict:
        # Baseline v1: naive direct record without weight guard or routing check
        oid = order_id or f"ORD-{uuid.uuid4().hex[:8].upper()}"
        path = [origin, destination] if origin != destination else [origin]
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO orders (id, origin, destination, weight_kg, fee_cents, status, route_path_json, hazmat, requires_cold, due_at_utc) "
                "VALUES (?, ?, ?, ?, ?, 'dispatched', ?, 0, 0, NULL)",
                (oid, origin, destination, int(weight_kg), int(fee_cents), json.dumps(path)),
            )
        return self.get_order(oid)

    def dispatch_split_v2(
        self,
        origin: str,
        destination: str,
        total_weight_kg: int,
        total_fee_cents: int,
        allocations: list[dict],
        hazmat: bool = False,
        requires_cold: bool = False,
        due_at: str | None = None,
        order_id: str | None = None,
    ) -> dict:
        raise NotImplementedError("Split-shipment dispatch not implemented")

    def get_order(self, order_id: str) -> dict:
        with self.db.lock:
            row = self.db.conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            if row is None:
                raise ValueError(f"Unknown order: {order_id}")
            legs = self.db.conn.execute(
                "SELECT id, order_id, vehicle_id, weight_kg, fee_cents, status, path_json "
                "FROM order_legs WHERE order_id = ? ORDER BY rowid",
                (order_id,),
            ).fetchall()
        return {
            "id": row["id"],
            "origin": row["origin"],
            "destination": row["destination"],
            "weight_kg": row["weight_kg"],
            "fee_cents": row["fee_cents"],
            "status": row["status"],
            "route_path": json.loads(row["route_path_json"]),
            "legs": [
                {
                    "id": l["id"],
                    "order_id": l["order_id"],
                    "vehicle_id": l["vehicle_id"],
                    "weight_kg": l["weight_kg"],
                    "fee_cents": l["fee_cents"],
                    "status": l["status"],
                    "path": json.loads(l["path_json"]),
                }
                for l in legs
            ],
        }

    def list_orders(self) -> list[dict]:
        with self.db.lock:
            rows = self.db.conn.execute("SELECT id FROM orders ORDER BY id").fetchall()
        return [self.get_order(r["id"]) for r in rows]
