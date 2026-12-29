#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_APP="${1:-${DISPATCHEVO_APP_DIR:-}}"

if [ -z "$TARGET_APP" ]; then
  if [ -d "/workspace/app" ]; then
    TARGET_APP="/workspace/app"
  else
    TARGET_APP="$(cd "$SCRIPT_DIR/../environment/app" && pwd)"
  fi
fi

echo "[solve.sh] Applying DispatchEvo reference solution to: $TARGET_APP"
for fn in db.py route_graph.py fleet_pool.py order_intake.py sla_monitor.py settlement_hook.py; do
  cp "$SCRIPT_DIR/ref_app/$fn" "$TARGET_APP/$fn"
done
echo "[solve.sh] Applied 6 upgraded modules cleanly."
