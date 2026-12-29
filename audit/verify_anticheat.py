#!/usr/bin/env python3
"""Anti-cheat, isolation, secret/PII scan, and 5-seed dynamic fuzzing for DispatchEvo."""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

PKG_ROOT = Path(__file__).resolve().parent.parent
ENV_APP = PKG_ROOT / "environment" / "app"
REF_APP = PKG_ROOT / "solution" / "ref_app"
TESTS_FILE = PKG_ROOT / "tests" / "test_outputs.py"
DOCKERFILE = PKG_ROOT / "environment" / "Dockerfile"
OUT_PATH = PKG_ROOT / "audit" / "anticheat_report.json"


def check_isolation() -> dict:
    df = DOCKERFILE.read_text(encoding="utf-8")
    copies_sol = bool(re.search(r"^\s*COPY\s+.*solution", df, flags=re.M | re.I))
    has_solve = (ENV_APP / "solve.sh").exists() or (ENV_APP.parent / "solution").exists()
    base_rg = (ENV_APP / "route_graph.py").read_text(encoding="utf-8")
    return {
        "passed": (not copies_sol) and (not has_solve) and ("NotImplementedError" in base_rg),
        "dockerfile_copies_solution": copies_sol,
        "solve_artifacts_in_environment": has_solve,
        "baseline_is_unsolved": "NotImplementedError" in base_rg,
    }


def check_secrets_and_pii() -> dict:
    pats = [
        ("github_classic_pat", re.compile(r"ghp_[A-Za-z0-9]{20,}")),
        ("github_fine_pat", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
        ("clawhunt_key", re.compile(r"cph_[A-Za-z0-9]{16,}")),
        ("cn_mobile_phone", re.compile(r"\b1[3-9]\d{9}\b")),
        ("android_host_path", re.compile(r"/data/user/0/")),
        ("private_key_block", re.compile(r"BEGIN (?:RSA |EC )?PRIVATE KEY")),
    ]
    hits = []
    for p in sorted(PKG_ROOT.rglob("*")):
        if not p.is_file() or p.suffix in (".gz", ".zip", ".pyc") or p.name == "verify_anticheat.py":
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        for label, rx in pats:
            if rx.search(txt):
                hits.append({"file": str(p.relative_to(PKG_ROOT)), "pattern": label})
    return {"passed": len(hits) == 0, "hits": hits}


def check_dynamic_seeds() -> dict:
    seeds = [101, 2026, 77777, 314159, 987654]
    runs = []
    with tempfile.TemporaryDirectory() as tmp:
        app_dir = Path(tmp) / "app"
        shutil.copytree(ENV_APP, app_dir)
        for f in REF_APP.glob("*.py"):
            shutil.copy2(f, app_dir / f.name)
        sys.path.insert(0, str(tmp))
        from app import Database, FleetPoolService, OrderIntakeService, RouteGraphService, SettlementHookService, SlaMonitorService, seed_database

        for seed in seeds:
            rng = random.Random(seed)
            db = Database(os.path.join(tmp, f"fz_{seed}.db"))
            seed_database(db)
            rg = RouteGraphService(db)
            fp = FleetPoolService(db)
            intake = OrderIntakeService(db, rg, fp)
            sla = SlaMonitorService(db)
            sh = SettlementHookService(db)

            w1 = rng.randint(5, 25)
            w2 = rng.randint(5, 25)
            fee = rng.randint(100, 9999)
            o = intake.dispatch_split_v2(
                "HUB-A", "HUB-E", w1 + w2, fee,
                [{"vehicle_id": "VEH-STD-1", "weight_kg": w1}, {"vehicle_id": "VEH-COLD-1", "weight_kg": w2}],
                due_at="2026-08-01T00:00:00Z",
            )
            fee_exact = sum(l["fee_cents"] for l in o["legs"]) == fee
            ev = sla.evaluate_sla(o["id"], "2026-08-01T00:00:00Z", "2026-08-01T00:01:00Z", fee)
            s1 = sh.emit_settlement(o["id"], ev["net_payout_cents"], f"fz-stl-{seed}")
            s2 = sh.emit_settlement(o["id"], ev["net_payout_cents"], f"fz-stl-{seed}")
            idem_ok = (not s1["duplicate"]) and s2["duplicate"] and s1["id"] == s2["id"]
            chain_ok = sh.verify_audit_chain()["valid"]
            runs.append({"seed": seed, "passed": fee_exact and idem_ok and chain_ok, "fee_exact": fee_exact, "idem_ok": idem_ok, "audit_ok": chain_ok})
            db.close()
    return {"passed": all(r["passed"] for r in runs), "runs": runs}


def main() -> int:
    iso = check_isolation()
    sec = check_secrets_and_pii()
    fuzz = check_dynamic_seeds()
    report = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "tests_sha256": hashlib.sha256(TESTS_FILE.read_bytes()).hexdigest(),
        "checks": {"solution_isolation": iso, "zero_secrets_or_pii": sec, "dynamic_multi_seed_fuzz": fuzz},
        "overall_passed": iso["passed"] and sec["passed"] and fuzz["passed"],
    }
    OUT_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report["overall_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
