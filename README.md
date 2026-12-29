# DispatchEvo — Multi-Hub Split-Shipment Logistics Evolution (`b4_logistics_evo_16875`)

Original Harbor-format benchmark task for **ClawHunt Order `#16875`** (`B4 跨模块功能演进·物流调度·困难·#07863`): cross-module evolution of a Python/SQLite logistics scheduler (`order_intake.py`, `route_graph.py`, `fleet_pool.py`, `sla_monitor.py`, `settlement_hook.py`, plus `db.py` & `seed_data.py`), upgrading single-depot dispatch into cycle-safe multi-hub split-shipment routing with atomic concurrent fleet capacity reservation, hazmat & cold-chain constraints, UTC SLA & temperature-excursion penalties, penny-exact largest-remainder fee splitting, idempotent settlement hooks, SHA-256 hash-chained audit logs, and full legacy v1 API parity.

## Acceptance Criteria Mapping (AC 1–6)

| AC | Requirement | Files |
| :--- | :--- | :--- |
| **AC 1** | Reproducible Harbor package (spec, env, ref, tests) | `task.toml`, `instruction.md`, `environment/`, `solution/`, `tests/test_outputs.py` |
| **AC 2** | Reference passes; empty/baseline fails | `audit/reference_test.log` (40/40 OK), `audit/baseline_test.log` |
| **AC 3** | Mutation testing validation | `audit/run_mutation_tests.py`, `audit/mutation_report.json` (12/12 killed) |
| **AC 4** | Milestones, DAG & checkpoints | `milestones/dependency_graph.md`, `milestones/checkpoints/check_m1..m5.py`, `milestones/run_metrics.json` |
| **AC 5** | Blind model trial & anti-cheat audit | `audit/model_trial_trace.md`, `audit/model_trial_grade.json`, `audit/verify_anticheat.py`, `audit/anticheat_report.json` |
| **AC 6** | Provenance & AI-training license | `LICENSE_AND_PROVENANCE.md`, `SHA256SUMS.txt` |

## One-Command Verification

```bash
# 1. Verify file integrity
sha256sum -c SHA256SUMS.txt

# 2. Confirm unsolved baseline v1 passes legacy checks (01-08) and fails target checks
DISPATCHEVO_TEST_ROOT="$PWD/environment" python3 -B -m unittest discover -s tests -v

# 3. Apply reference solution to a clean temp copy and verify 40/40 pass
TMP="$(mktemp -d)" && cp -r environment/app "$TMP/app" && bash solution/solve.sh "$TMP/app" && DISPATCHEVO_TEST_ROOT="$TMP" python3 -B -m unittest discover -s tests -v && rm -rf "$TMP"

# 4. Re-run 12-mutant validation and anti-cheat audit
python3 -B audit/run_mutation_tests.py
python3 -B audit/verify_anticheat.py
```

See `audit/ENVIRONMENT_NOTE.md` for honest host runtime disclosure (Android ARM64 `Python 3.14.10`; `Dockerfile` pins `python:3.11.11-slim`).
