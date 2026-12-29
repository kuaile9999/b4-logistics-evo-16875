"""SLA & cold-chain temperature monitor (baseline v1 — stubs)."""
from __future__ import annotations

from .db import Database


class SlaMonitorService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def record_temp_reading(self, order_id: str, temp_deci_c: int, recorded_at: str) -> dict:
        raise NotImplementedError("Cold-chain temperature reading not implemented")

    def evaluate_sla(
        self,
        order_id: str,
        due_at: str,
        delivered_at: str,
        base_fee_cents: int,
        requires_cold: bool = False,
    ) -> dict:
        raise NotImplementedError("UTC SLA evaluation not implemented")
