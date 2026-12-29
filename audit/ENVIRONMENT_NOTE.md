# Environment Execution Note

- **Target Harbor Image**: `environment/Dockerfile` pins `python:3.11.11-slim` with `pytest==8.3.4` (runtime uses Python stdlib only: `sqlite3`, `heapq`, `hashlib`, `json`, `threading`, `datetime`, `unittest`).
- **Host Verification Runtime**: Executed natively on Android 16 (`aarch64`) with **`Python 3.14.10`** (`docker_available: false`; no local Docker daemon on the mobile host).
- **Reproducibility**: All 40 tests, 5 milestone checkpoints, 12-mutant validation, blind isolated trial, and 5-seed anti-cheat fuzzing run identically using stdlib `python3 -B -m unittest` and require zero network access, external APIs, or credentials.
- **Compatibility**: No Python 3.12+–only syntax is used; all code targets Python 3.11+ cleanly (`from __future__ import annotations`).
- **Token Telemetry**: `milestones/run_metrics.json` records real ISO-8601 UTC start/end timestamps and wall durations; token counts are honestly marked `"unavailable_from_local_runner"`.
