"""Order intake & split-shipment dispatch service (reference)."""
from __future__ import annotations

import json
import uuid

from .db import Database, is_strict_int, normalize_utc
from .fleet_pool import FleetPoolService
from .route_graph import RouteGraphService


def _allocate_fees(total_fee_cents: int, total_weight_kg: int, allocations: list[dict]) -> list[int]:
    shares: list[int] = []
    remainders: list[tuple[int, int, int]] = []
    used = 0
    for idx, item in enumerate(allocations):
        base, rem = divmod(total_fee_cents * item["weight_kg"], total_weight_kg)
        shares.append(base)
        used += base
        remainders.append((rem, -idx, idx))
    leftover = total_fee_cents - used
    remainders.sort(reverse=True)
    for k in range(leftover):
        shares[remainders[k][2]] += 1
    return shares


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
        if not is_strict_int(weight_kg) or weight_kg <= 0:
            raise ValueError("weight_kg must be a positive integer")
        if not is_strict_int(fee_cents) or fee_cents <= 0:
            raise ValueError("fee_cents must be a positive integer")
        route = self.routes.find_best_route(origin, destination)
        oid = order_id or f"ORD-{uuid.uuid4().hex[:8].upper()}"
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO orders (id, origin, destination, weight_kg, fee_cents, status, route_path_json, hazmat, requires_cold, due_at_utc) "
                "VALUES (?, ?, ?, ?, ?, 'dispatched', ?, 0, 0, NULL)",
                (oid, origin, destination, weight_kg, fee_cents, json.dumps(route["path"])),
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
        if not is_strict_int(total_weight_kg) or total_weight_kg <= 0:
            raise ValueError("total_weight_kg must be a positive integer")
        if not is_strict_int(total_fee_cents) or total_fee_cents <= 0:
            raise ValueError("total_fee_cents must be a positive integer")
        if not allocations:
            raise ValueError("allocations must be non-empty")
        weight_sum = 0
        for item in allocations:
            w = item.get("weight_kg")
            if not is_strict_int(w) or w <= 0:
                raise ValueError("Each allocation weight_kg must be a positive integer")
            weight_sum += w
        if weight_sum != total_weight_kg:
            raise ValueError(f"Weight conservation failed: sum={weight_sum} != total={total_weight_kg}")

        due_utc = normalize_utc(due_at) if due_at is not None else None
        route = self.routes.find_best_route(origin, destination, requires_cold=requires_cold)
        leg_fees = _allocate_fees(total_fee_cents, total_weight_kg, allocations)
        oid = order_id or f"ORD-{uuid.uuid4().hex[:8].upper()}"

        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO orders (id, origin, destination, weight_kg, fee_cents, status, route_path_json, hazmat, requires_cold, due_at_utc) "
                "VALUES (?, ?, ?, ?, ?, 'dispatched', ?, ?, ?, ?)",
                (oid, origin, destination, total_weight_kg, total_fee_cents, json.dumps(route["path"]), int(bool(hazmat)), int(bool(requires_cold)), due_utc),
            )
            for idx, (item, lfee) in enumerate(zip(allocations, leg_fees), 1):
                self.fleet.reserve_capacity(
                    item["vehicle_id"],
                    item["weight_kg"],
                    hazmat=hazmat,
                    requires_cold=requires_cold,
                )
                lid = f"{oid}-L{idx}"
                conn.execute(
                    "INSERT INTO order_legs (id, order_id, vehicle_id, weight_kg, fee_cents, status, path_json) "
                    "VALUES (?, ?, ?, ?, ?, 'pending', ?)",
                    (lid, oid, item["vehicle_id"], item["weight_kg"], lfee, json.dumps(route["path"])),
                )
        return self.get_order(oid)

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
            "hazmat": bool(row["hazmat"]),
            "requires_cold": bool(row["requires_cold"]),
            "due_at_utc": row["due_at_utc"],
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
