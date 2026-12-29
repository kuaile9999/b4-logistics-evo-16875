#!/usr/bin/env python3
"""Milestone M2 checkpoint: Atomic fleet capacity reservation, hazmat & leg FSM."""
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
        db = Database(os.path.join(tmp, "m2.db"))
        seed_database(db)
        fp = FleetPoolService(db)
        intake = OrderIntakeService(db, RouteGraphService(db), fp)
        try:
            fp.reserve_capacity("VEH-STD-1", 10, hazmat=True)
            errors.append("hazmat_bypassed")
        except ValueError:
            pass
        o = intake.dispatch_split_v2("HUB-A", "HUB-E", 20, 800, [{"vehicle_id": "VEH-STD-1", "weight_kg": 20}])
        try:
            fp.transition_leg_status(o["legs"][0]["id"], "delivered")
            errors.append("invalid_fsm_allowed")
        except ValueError:
            pass
        fp.transition_leg_status(o["legs"][0]["id"], "cancelled")
        if fp.get_vehicle("VEH-STD-1")["reserved_kg"] != 0:
            errors.append("cancel_did_not_release")
        db.close()
    passed = not errors
    print(json.dumps({"checkpoint": "m2", "passed": passed, "errors": errors}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
