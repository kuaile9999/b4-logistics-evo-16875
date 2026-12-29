"""Fleet capacity pool & leg state machine (reference)."""
from __future__ import annotations

import json

from .db import Database, is_strict_int

ALLOWED_LEG_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"in_transit", "cancelled"},
    "in_transit": {"delivered"},
    "delivered": set(),
    "cancelled": set(),
}


class FleetPoolService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def get_vehicle(self, vehicle_id: str) -> dict:
        with self.db.lock:
            row = self.db.conn.execute(
                "SELECT id, capacity_kg, reserved_kg, hazmat_ok, cold_ok FROM vehicles WHERE id = ?",
                (vehicle_id,),
            ).fetchone()
        if row is None:
            raise ValueError(f"Unknown vehicle: {vehicle_id}")
        d = dict(row)
        d["available_kg"] = int(d["capacity_kg"]) - int(d["reserved_kg"])
        return d

    def reserve_capacity(
        self,
        vehicle_id: str,
        weight_kg: int,
        hazmat: bool = False,
        requires_cold: bool = False,
    ) -> dict:
        if not is_strict_int(weight_kg) or weight_kg <= 0:
            raise ValueError("weight_kg must be a positive integer")
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT id, capacity_kg, reserved_kg, hazmat_ok, cold_ok FROM vehicles WHERE id = ?",
                (vehicle_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"Unknown vehicle: {vehicle_id}")
            if hazmat and int(row["hazmat_ok"]) != 1:
                raise ValueError(f"Vehicle {vehicle_id} is not certified for hazmat cargo")
            if requires_cold and int(row["cold_ok"]) != 1:
                raise ValueError(f"Vehicle {vehicle_id} does not support cold-chain cargo")
            if int(row["reserved_kg"]) + weight_kg > int(row["capacity_kg"]):
                raise ValueError(
                    f"Insufficient capacity on {vehicle_id}: "
                    f"available={int(row['capacity_kg']) - int(row['reserved_kg'])}, requested={weight_kg}"
                )
            conn.execute(
                "UPDATE vehicles SET reserved_kg = reserved_kg + ? WHERE id = ?",
                (weight_kg, vehicle_id),
            )
        return self.get_vehicle(vehicle_id)

    def release_capacity(self, vehicle_id: str, weight_kg: int) -> dict:
        if not is_strict_int(weight_kg) or weight_kg <= 0:
            raise ValueError("weight_kg must be a positive integer")
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT reserved_kg FROM vehicles WHERE id = ?",
                (vehicle_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"Unknown vehicle: {vehicle_id}")
            if int(row["reserved_kg"]) - weight_kg < 0:
                raise ValueError(f"Cannot release more than reserved on {vehicle_id}")
            conn.execute(
                "UPDATE vehicles SET reserved_kg = reserved_kg - ? WHERE id = ?",
                (weight_kg, vehicle_id),
            )
        return self.get_vehicle(vehicle_id)

    def transition_leg_status(self, leg_id: str, new_status: str) -> dict:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT id, order_id, vehicle_id, weight_kg, fee_cents, status, path_json "
                "FROM order_legs WHERE id = ?",
                (leg_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"Unknown leg: {leg_id}")
            cur_status = row["status"]
            allowed = ALLOWED_LEG_TRANSITIONS.get(cur_status, set())
            if new_status not in allowed:
                raise ValueError(f"Invalid leg transition: {cur_status} -> {new_status}")
            conn.execute("UPDATE order_legs SET status = ? WHERE id = ?", (new_status, leg_id))
            if cur_status == "pending" and new_status == "cancelled":
                self.release_capacity(row["vehicle_id"], int(row["weight_kg"]))
            updated = conn.execute(
                "SELECT id, order_id, vehicle_id, weight_kg, fee_cents, status, path_json "
                "FROM order_legs WHERE id = ?",
                (leg_id,),
            ).fetchone()
        return {
            "id": updated["id"],
            "order_id": updated["order_id"],
            "vehicle_id": updated["vehicle_id"],
            "weight_kg": updated["weight_kg"],
            "fee_cents": updated["fee_cents"],
            "status": updated["status"],
            "path": json.loads(updated["path_json"]),
        }
