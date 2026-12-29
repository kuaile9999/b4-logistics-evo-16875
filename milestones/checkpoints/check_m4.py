#!/usr/bin/env python3
"""Milestone M4 checkpoint: UTC SLA cutoff & cold-chain excursion penalties."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.environ.get("DISPATCHEVO_TEST_ROOT") or str(Path(__file__).resolve().parents[2] / "environment")
sys.path.insert(0, ROOT)

from app import Database, SlaMonitorService, seed_database  # noqa: E402


def main() -> int:
    errors: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(os.path.join(tmp, "m4.db"))
        seed_database(db)
        sla = SlaMonitorService(db)
        sla.record_temp_reading("ORD-SEED-003", 90, "2026-06-01T01:00:00Z")
        res = sla.evaluate_sla("ORD-SEED-003", "2026-06-01T08:00:00+08:00", "2026-06-01T00:00:01Z", 1000, requires_cold=True)
        if not res["late"] or not res["excursion"] or res["net_payout_cents"] != 750:
            errors.append("sla_penalty_wrong")
        db.close()
    passed = not errors
    print(json.dumps({"checkpoint": "m4", "passed": passed, "errors": errors}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
