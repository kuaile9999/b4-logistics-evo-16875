#!/usr/bin/env python3
"""Milestone M5 checkpoint: Idempotent settlement hooks & SHA-256 audit chain."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.environ.get("DISPATCHEVO_TEST_ROOT") or str(Path(__file__).resolve().parents[2] / "environment")
sys.path.insert(0, ROOT)

from app import Database, SettlementHookService, seed_database  # noqa: E402


def main() -> int:
    errors: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(os.path.join(tmp, "m5.db"))
        seed_database(db)
        sh = SettlementHookService(db)
        s1 = sh.emit_settlement("ORD-SEED-001", 1500, "m5-key")
        s2 = sh.emit_settlement("ORD-SEED-001", 1500, "m5-key")
        if s1["id"] != s2["id"] or s1["duplicate"] or not s2["duplicate"]:
            errors.append("duplicate_settlement_fired")
        if not sh.verify_audit_chain()["valid"]:
            errors.append("audit_chain_invalid")
        with db.transaction() as conn:
            conn.execute("UPDATE audit_events SET payload_json = '{}' WHERE seq = 1")
        if sh.verify_audit_chain()["valid"]:
            errors.append("tamper_not_detected")
        db.close()
    passed = not errors
    print(json.dumps({"checkpoint": "m5", "passed": passed, "errors": errors}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
