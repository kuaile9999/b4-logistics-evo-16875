"""Fleet capacity pool & leg state machine (baseline v1 — stubs)."""
from __future__ import annotations

from .db import Database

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
        raise NotImplementedError("Atomic capacity reservation not implemented")

    def release_capacity(self, vehicle_id: str, weight_kg: int) -> dict:
        raise NotImplementedError("Capacity release not implemented")

    def transition_leg_status(self, leg_id: str, new_status: str) -> dict:
        raise NotImplementedError("Leg state machine not implemented")
