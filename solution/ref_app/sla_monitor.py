"""SLA & cold-chain temperature monitor (reference)."""
from __future__ import annotations

from .db import Database, is_strict_int, normalize_utc

COLD_MIN_DECI_C = 20
COLD_MAX_DECI_C = 80


class SlaMonitorService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def record_temp_reading(self, order_id: str, temp_deci_c: int, recorded_at: str) -> dict:
        if not is_strict_int(temp_deci_c):
            raise ValueError("temp_deci_c must be an integer (tenths of C)")
        rec_utc = normalize_utc(recorded_at)
        excursion = temp_deci_c < COLD_MIN_DECI_C or temp_deci_c > COLD_MAX_DECI_C
        with self.db.transaction() as conn:
            row = conn.execute("SELECT id FROM orders WHERE id = ?", (order_id,)).fetchone()
            if row is None:
                raise ValueError(f"Unknown order: {order_id}")
            conn.execute(
                "INSERT INTO temp_readings (order_id, temp_deci_c, recorded_at_utc) VALUES (?, ?, ?)",
                (order_id, temp_deci_c, rec_utc),
            )
        return {
            "order_id": order_id,
            "temp_deci_c": temp_deci_c,
            "recorded_at_utc": rec_utc,
            "excursion": excursion,
        }

    def evaluate_sla(
        self,
        order_id: str,
        due_at: str,
        delivered_at: str,
        base_fee_cents: int,
        requires_cold: bool = False,
    ) -> dict:
        if not is_strict_int(base_fee_cents) or base_fee_cents < 0:
            raise ValueError("base_fee_cents must be a non-negative integer")
        due_utc = normalize_utc(due_at)
        delivered_utc = normalize_utc(delivered_at)
        late = delivered_utc > due_utc
        excursion = False
        if requires_cold:
            with self.db.lock:
                row = self.db.conn.execute(
                    "SELECT 1 FROM temp_readings WHERE order_id = ? AND (temp_deci_c < ? OR temp_deci_c > ?) LIMIT 1",
                    (order_id, COLD_MIN_DECI_C, COLD_MAX_DECI_C),
                ).fetchone()
            excursion = row is not None

        late_penalty_cents = (base_fee_cents * 1000 + 5000) // 10000 if late else 0
        cold_penalty_cents = (base_fee_cents * 1500 + 5000) // 10000 if excursion else 0
        total_penalty_cents = min(base_fee_cents, late_penalty_cents + cold_penalty_cents)
        net_payout_cents = base_fee_cents - total_penalty_cents
        return {
            "order_id": order_id,
            "due_at_utc": due_utc,
            "delivered_at_utc": delivered_utc,
            "late": late,
            "excursion": excursion,
            "late_penalty_cents": late_penalty_cents,
            "cold_penalty_cents": cold_penalty_cents,
            "total_penalty_cents": total_penalty_cents,
            "net_payout_cents": net_payout_cents,
        }
