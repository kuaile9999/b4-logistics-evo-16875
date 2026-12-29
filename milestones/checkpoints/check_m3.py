#!/usr/bin/env python3
"""Milestone M3 checkpoint: Split-shipment penny conservation & atomic rollback."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.environ.get("DISPATCHEVO_TEST_ROOT") or str(Path(__file__).resolve().parents[2] / "environment")
sys.path.insert(0, ROOT)

from app import Database, FleetPoolService, OrderIntakeService, RouteGraphService, seed_database  # noqa: E402


def main() -> int:
    errors: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(os.path.join(tmp, "m3.db"))
        seed_database(db)
        fp = FleetPoolService(db)
        intake = OrderIntakeService(db, RouteGraphService(db), fp)
        o = intake.dispatch_split_v2(
            "HUB-A", "HUB-E", 3, 100,
            [{"vehicle_id": "VEH-STD-1", "weight_kg": 1}, {"vehicle_id": "VEH-COLD-1", "weight_kg": 1}, {"vehicle_id": "VEH-HAZ-1", "weight_kg": 1}],
        )
        if [l["fee_cents"] for l in o["legs"]] != [34, 33, 33]:
            errors.append("fee_split_drift")
        try:
            intake.dispatch_split_v2(
                "HUB-A", "HUB-E", 100, 1000,
                [{"vehicle_id": "VEH-STD-1", "weight_kg": 40}, {"vehicle_id": "VEH-FULL-1", "weight_kg": 60}],
            )
            errors.append("oversized_split_allowed")
        except ValueError:
            pass
        if fp.get_vehicle("VEH-STD-1")["reserved_kg"] != 1:
            errors.append("partial_split_rollback_leak")
        db.close()
    passed = not errors
    print(json.dumps({"checkpoint": "m3", "passed": passed, "errors": errors}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
