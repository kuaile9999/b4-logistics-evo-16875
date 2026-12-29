#!/usr/bin/env python3
"""Milestone M1 checkpoint: Cycle-safe multi-hub route graph & cache invalidation."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.environ.get("DISPATCHEVO_TEST_ROOT") or str(Path(__file__).resolve().parents[2] / "environment")
sys.path.insert(0, ROOT)

from app import Database, RouteGraphService, seed_database  # noqa: E402


def main() -> int:
    errors: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(os.path.join(tmp, "m1.db"))
        seed_database(db)
        rg = RouteGraphService(db)
        r1 = rg.find_best_route("HUB-A", "HUB-E")
        if r1["total_cost_cents"] != 1250:
            errors.append("wrong_shortest_cost")
        rg.update_edge_cost("HUB-B", "HUB-D", 100)
        r2 = rg.find_best_route("HUB-A", "HUB-E")
        if r2["total_cost_cents"] != 800:
            errors.append("stale_route_cache")
        try:
            rg.find_best_route("HUB-B", "HUB-A")
            errors.append("unreachable_not_rejected")
        except ValueError:
            pass
        db.close()
    passed = not errors
    print(json.dumps({"checkpoint": "m1", "passed": passed, "errors": errors}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
