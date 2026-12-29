#!/usr/bin/env python3
"""12-mutant validation harness for DispatchEvo (b4_logistics_evo_16875)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

PKG_ROOT = Path(__file__).resolve().parent.parent
ENV_APP = PKG_ROOT / "environment" / "app"
REF_APP = PKG_ROOT / "solution" / "ref_app"
OUT_PATH = PKG_ROOT / "audit" / "mutation_report.json"

MUTANTS = [
    ("M01", "fleet_pool.py", "Allow vehicle capacity oversell",
     'if int(row["reserved_kg"]) + weight_kg > int(row["capacity_kg"]):', 'if False:'),
    ("M02", "order_intake.py", "Drop largest-remainder penny distribution in split fee",
     "shares[remainders[k][2]] += 1", "pass"),
    ("M03", "route_graph.py", "Disable visited-node cycle guard in Dijkstra",
     "            if node in visited:\n                continue\n            visited.add(node)",
     "            if False:\n                continue"),
    ("M04", "sla_monitor.py", "Skip cold-chain excursion penalty",
     "cold_penalty_cents = (base_fee_cents * 1500 + 5000) // 10000 if excursion else 0",
     "cold_penalty_cents = 0"),
    ("M05", "db.py", "Ignore timezone offset during UTC normalization",
     'return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")',
     'return dt.strftime("%Y-%m-%dT%H:%M:%SZ")'),
    ("M06", "order_intake.py", "Break legacy v1 response key route_path",
     '"route_path": json.loads(row["route_path_json"]),',
     '"path_v2": json.loads(row["route_path_json"]),'),
    ("M07", "order_intake.py", "Commit each split leg separately (partial rollback leak)",
     'with self.db.transaction() as conn:\n            conn.execute(\n                "INSERT INTO orders',
     'if True:\n            with self.db.transaction() as conn:\n                conn.execute(\n                    "INSERT INTO orders'),
    ("M08", "settlement_hook.py", "Bypass idempotency check and allow duplicate settlement hook",
     "if existing is not None:", "if False:"),
    ("M09", "route_graph.py", "Skip route cache invalidation on update_edge_cost",
     "self._cache.clear()", "pass"),
    ("M10", "fleet_pool.py", "Bypass leg state-machine transition check",
     "if new_status not in allowed:", "if False:"),
    ("M11", "order_intake.py", "Allow non-positive weight in dispatch_v1",
     "if not is_strict_int(weight_kg) or weight_kg <= 0:", "if False:"),
    ("M12", "fleet_pool.py", "Bypass hazmat certification check",
     'if hazmat and int(row["hazmat_ok"]) != 1:', "if False:"),
]


def _extract_killing_tests(output: str) -> list[str]:
    hits = []
    for line in output.splitlines():
        m = re.match(r"^(?:FAIL|ERROR):\s+(test_\w+)", line.strip())
        if m:
            hits.append(m.group(1))
    return sorted(set(hits))


def main() -> int:
    started = datetime.now(timezone.utc)
    results = []
    for mid, rel_file, desc, old, new in MUTANTS:
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            shutil.copytree(ENV_APP, app_dir)
            for f in REF_APP.glob("*.py"):
                shutil.copy2(f, app_dir / f.name)
            target = app_dir / rel_file
            src = target.read_text(encoding="utf-8")
            assert old in src, f"{mid}: pattern not found in {rel_file}"
            target.write_text(src.replace(old, new, 1), encoding="utf-8")

            # For M07 make the per-leg loop commit individually after order insert so partial leak is semantic
            if mid == "M07":
                src2 = target.read_text(encoding="utf-8")
                target.write_text(
                    src2.replace(
                        '            for idx, (item, lfee) in enumerate(zip(allocations, leg_fees), 1):\n'
                        '                self.fleet.reserve_capacity(\n'
                        '                    item["vehicle_id"],\n'
                        '                    item["weight_kg"],\n'
                        '                    hazmat=hazmat,\n'
                        '                    requires_cold=requires_cold,\n'
                        '                )\n'
                        '                lid = f"{oid}-L{idx}"\n'
                        '                conn.execute(\n'
                        '                    "INSERT INTO order_legs (id, order_id, vehicle_id, weight_kg, fee_cents, status, path_json) "\n'
                        '                    "VALUES (?, ?, ?, ?, ?, \'pending\', ?)",\n'
                        '                    (lid, oid, item["vehicle_id"], item["weight_kg"], lfee, json.dumps(route["path"])),\n'
                        '                )',
                        '        for idx, (item, lfee) in enumerate(zip(allocations, leg_fees), 1):\n'
                        '            self.fleet.reserve_capacity(\n'
                        '                item["vehicle_id"],\n'
                        '                item["weight_kg"],\n'
                        '                hazmat=hazmat,\n'
                        '                requires_cold=requires_cold,\n'
                        '            )\n'
                        '            lid = f"{oid}-L{idx}"\n'
                        '            with self.db.transaction() as c2:\n'
                        '                c2.execute(\n'
                        '                    "INSERT INTO order_legs (id, order_id, vehicle_id, weight_kg, fee_cents, status, path_json) "\n'
                        '                    "VALUES (?, ?, ?, ?, ?, \'pending\', ?)",\n'
                        '                    (lid, oid, item["vehicle_id"], item["weight_kg"], lfee, json.dumps(route["path"])),\n'
                        '                )',
                        1,
                    ),
                    encoding="utf-8",
                )

            env = os.environ.copy()
            env["DISPATCHEVO_TEST_ROOT"] = tmp
            t0 = datetime.now(timezone.utc)
            proc = subprocess.run(
                [sys.executable, "-B", "-m", "unittest", "discover", "-s", str(PKG_ROOT / "tests")],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            dur_ms = int((datetime.now(timezone.utc) - t0).total_seconds() * 1000)
            combined = proc.stdout + "\n" + proc.stderr
            killed = proc.returncode != 0
            results.append({
                "mutant_id": mid,
                "file": rel_file,
                "description": desc,
                "status": "KILLED" if killed else "SURVIVED",
                "exit_code": proc.returncode,
                "duration_ms": dur_ms,
                "killing_tests": _extract_killing_tests(combined),
            })

    finished = datetime.now(timezone.utc)
    killed_cnt = sum(1 for r in results if r["status"] == "KILLED")
    report = {
        "started_at": started.isoformat(),
        "finished_at": finished.isoformat(),
        "total_mutants": len(results),
        "killed": killed_cnt,
        "survived": len(results) - killed_cnt,
        "kill_rate_pct": round(100.0 * killed_cnt / len(results), 1),
        "mutants": results,
    }
    OUT_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"MUTATION_SUMMARY: {killed_cnt}/{len(results)} killed ({report['kill_rate_pct']}%)")
    for r in results:
        print(f"  {r['mutant_id']} ({r['file']}): {r['status']} tests={r['killing_tests']}")
    return 0 if killed_cnt == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
