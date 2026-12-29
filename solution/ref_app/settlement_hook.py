"""Idempotent settlement hooks & SHA-256 hash-chained audit trail (reference)."""
from __future__ import annotations

import hashlib
import json
import uuid

from .db import Database, is_strict_int, normalize_utc

GENESIS_HASH = "0" * 64


def _compute_entry_hash(seq: int, prev_hash: str, event_type: str, actor: str, payload_json: str, created_at_utc: str) -> str:
    raw = f"{seq}|{prev_hash}|{event_type}|{actor}|{payload_json}|{created_at_utc}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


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
        if not is_strict_int(net_payout_cents) or net_payout_cents < 0:
            raise ValueError("net_payout_cents must be a non-negative integer")
        if not idempotency_key or not isinstance(idempotency_key, str):
            raise ValueError("idempotency_key must be a non-empty string")
        ts = normalize_utc(settled_at)
        with self.db.transaction() as conn:
            existing = conn.execute(
                "SELECT id, order_id, net_payout_cents, idempotency_key, settled_at_utc "
                "FROM settlement_hooks WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if existing is not None:
                res = dict(existing)
                res["duplicate"] = True
                return res
            orow = conn.execute("SELECT id FROM orders WHERE id = ?", (order_id,)).fetchone()
            if orow is None:
                raise ValueError(f"Unknown order: {order_id}")
            sid = f"STL-{uuid.uuid4().hex[:8].upper()}"
            conn.execute(
                "INSERT INTO settlement_hooks (id, order_id, net_payout_cents, idempotency_key, settled_at_utc) "
                "VALUES (?, ?, ?, ?, ?)",
                (sid, order_id, net_payout_cents, idempotency_key, ts),
            )
            self.append_audit_event(
                "settlement.emitted",
                actor,
                {"settlement_id": sid, "order_id": order_id, "net_payout_cents": net_payout_cents, "idempotency_key": idempotency_key},
                created_at_utc=ts,
            )
        return {
            "id": sid,
            "order_id": order_id,
            "net_payout_cents": net_payout_cents,
            "idempotency_key": idempotency_key,
            "settled_at_utc": ts,
            "duplicate": False,
        }

    def list_settlements(self, order_id: str | None = None) -> list[dict]:
        with self.db.lock:
            if order_id is None:
                rows = self.db.conn.execute(
                    "SELECT id, order_id, net_payout_cents, idempotency_key, settled_at_utc "
                    "FROM settlement_hooks ORDER BY rowid"
                ).fetchall()
            else:
                rows = self.db.conn.execute(
                    "SELECT id, order_id, net_payout_cents, idempotency_key, settled_at_utc "
                    "FROM settlement_hooks WHERE order_id = ? ORDER BY rowid",
                    (order_id,),
                ).fetchall()
        return [dict(r) for r in rows]

    def append_audit_event(
        self,
        event_type: str,
        actor: str,
        payload: dict,
        created_at_utc: str | None = None,
    ) -> dict:
        ts = normalize_utc(created_at_utc)
        payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        with self.db.transaction() as conn:
            last = conn.execute(
                "SELECT seq, entry_hash FROM audit_events ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            if last is None:
                seq = 1
                prev_hash = GENESIS_HASH
            else:
                seq = int(last["seq"]) + 1
                prev_hash = last["entry_hash"]
            entry_hash = _compute_entry_hash(seq, prev_hash, event_type, actor, payload_json, ts)
            conn.execute(
                "INSERT INTO audit_events (seq, prev_hash, entry_hash, event_type, actor, payload_json, created_at_utc) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (seq, prev_hash, entry_hash, event_type, actor, payload_json, ts),
            )
        return {
            "seq": seq,
            "prev_hash": prev_hash,
            "entry_hash": entry_hash,
            "event_type": event_type,
            "actor": actor,
            "payload": payload,
            "created_at_utc": ts,
        }

    def verify_audit_chain(self) -> dict:
        with self.db.lock:
            rows = self.db.conn.execute(
                "SELECT seq, prev_hash, entry_hash, event_type, actor, payload_json, created_at_utc "
                "FROM audit_events ORDER BY seq ASC"
            ).fetchall()
        expected_prev = GENESIS_HASH
        expected_seq = 1
        for r in rows:
            seq = int(r["seq"])
            if seq != expected_seq:
                return {"valid": False, "length": len(rows), "error": "sequence_gap", "broken_seq": seq}
            if r["prev_hash"] != expected_prev:
                return {"valid": False, "length": len(rows), "error": "prev_hash_mismatch", "broken_seq": seq}
            recomputed = _compute_entry_hash(
                seq, r["prev_hash"], r["event_type"], r["actor"], r["payload_json"], r["created_at_utc"]
            )
            if r["entry_hash"] != recomputed:
                return {"valid": False, "length": len(rows), "error": "entry_hash_mismatch", "broken_seq": seq}
            expected_prev = r["entry_hash"]
            expected_seq += 1
        return {"valid": True, "length": len(rows), "error": None, "broken_seq": None}
