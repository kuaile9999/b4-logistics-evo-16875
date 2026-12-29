"""Idempotent settlement hooks & SHA-256 hash-chained audit trail (baseline v1 — stubs)."""
from __future__ import annotations

from .db import Database

GENESIS_HASH = "0" * 64


class SettlementHookService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def emit_settlement(
        self,
        order_id: str,
        net_payout_cents: int,
        idempotency_key: str,
        actor: str = "dispatcher",
        settled_at: str | None = None,
    ) -> dict:
        raise NotImplementedError("Idempotent settlement hook not implemented")

    def list_settlements(self, order_id: str | None = None) -> list[dict]:
        raise NotImplementedError("Settlement listing not implemented")

    def append_audit_event(
        self,
        event_type: str,
        actor: str,
        payload: dict,
        created_at_utc: str | None = None,
    ) -> dict:
        raise NotImplementedError("Audit event chaining not implemented")

    def verify_audit_chain(self) -> dict:
        raise NotImplementedError("Audit chain verification not implemented")
