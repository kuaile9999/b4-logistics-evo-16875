# DispatchEvo — Multi-Hub Split-Shipment Logistics Evolution

You are maintaining **DispatchEvo**, a Python/SQLite logistics dispatch engine inside `app/`.
Legacy single-depot v1 callers already depend on `dispatch_v1`, `get_order`, and `list_orders`.
Upgrade the 5 coupled modules using **Python standard library only** while keeping all legacy v1 callers 100% compatible.

## Existing Layout (`app/`)
- `db.py` — `Database(path)` wrapping SQLite (`WAL`, `foreign_keys=ON`, `busy_timeout=5000`, `RLock`, `transaction()` using `BEGIN IMMEDIATE`).
- `seed_data.py` — `seed_database(db)` populates synthetic hubs (`HUB-A..HUB-E`) with directed edges (including cycles `HUB-B -> HUB-C -> HUB-B` and `HUB-C -> HUB-D -> HUB-B`), 4 vehicles (`VEH-STD-1`, `VEH-COLD-1`, `VEH-HAZ-1`, `VEH-FULL-1`), and 4 baseline v1 orders (`ORD-SEED-001..004`).
- `route_graph.py` — `RouteGraphService(db)`
- `fleet_pool.py` — `FleetPoolService(db)`
- `order_intake.py` — `OrderIntakeService(db, routes, fleet)`
- `sla_monitor.py` — `SlaMonitorService(db)`
- `settlement_hook.py` — `SettlementHookService(db)`

Do **not** modify `seed_data.py` or break existing v1 return keys.

---

## Module 1 — `route_graph.py` (`RouteGraphService`)
The hub network contains cycles. Maintain an internal route cache invalidated whenever edge costs change.
- `find_best_route(origin: str, destination: str, requires_cold: bool = False) -> dict`:
  - Raise `ValueError` if `origin` or `destination` is unknown or unreachable (respecting `requires_cold`, which only traverses edges with `cold_supported = 1`).
  - If `origin == destination`, return `{"path": [origin], "total_cost_cents": 0, "hops": 0}`.
  - Run Dijkstra shortest path with a `visited` set and step guard so cycles **always terminate** cleanly (tie-break deterministically by lexicographic path order if equal cost).
  - Return `{"path": [...], "total_cost_cents": int, "hops": len(path) - 1}`.
  - Cache computed routes keyed by `(origin, destination, requires_cold)`.
- `update_edge_cost(src: str, dst: str, cost_cents: int) -> dict`:
  - Validate `cost_cents` is a strict positive integer (`> 0`, not `bool`) and edge `(src, dst)` exists (`ValueError` otherwise).
  - Update `hub_edges.cost_cents` in SQLite and **invalidate the route cache**.
  - Return `{"src": src, "dst": dst, "cost_cents": cost_cents}`.
- `list_edges() -> list[dict]`:
  - Return all edges ordered by `(src, dst)` with keys `src`, `dst`, `cost_cents`, `cold_supported`.

---

## Module 2 — `fleet_pool.py` (`FleetPoolService`)
All reservations and releases run atomically inside `db.transaction()`.
- `get_vehicle(vehicle_id: str) -> dict`:
  - Raise `ValueError` if unknown. Return `{"id", "capacity_kg", "reserved_kg", "available_kg", "hazmat_ok", "cold_ok"}`.
- `reserve_capacity(vehicle_id: str, weight_kg: int, hazmat: bool = False, requires_cold: bool = False) -> dict`:
  - Validate `weight_kg` is a strict positive integer (`> 0`, not `bool`).
  - Check vehicle exists; enforce `hazmat_ok == 1` when `hazmat=True`, and `cold_ok == 1` when `requires_cold=True` (raise `ValueError` if not supported).
  - Atomically check `reserved_kg + weight_kg <= capacity_kg` (raise `ValueError` if insufficient capacity — zero oversell under 12+ concurrent threads).
  - Update `reserved_kg` and return updated vehicle dict (including `"available_kg"`).
- `release_capacity(vehicle_id: str, weight_kg: int) -> dict`:
  - Validate `weight_kg` is a strict positive integer, vehicle exists, and `reserved_kg - weight_kg >= 0` (`ValueError` otherwise).
  - Subtract `weight_kg` from `reserved_kg` and return updated vehicle dict.
- **Leg state machine (`ALLOWED_LEG_TRANSITIONS`)**:
  - `"pending"` → `{"in_transit", "cancelled"}`
  - `"in_transit"` → `{"delivered"}`
  - `"delivered"` → `set()` (terminal)
  - `"cancelled"` → `set()` (terminal)
- `transition_leg_status(leg_id: str, new_status: str) -> dict`:
  - Raise `ValueError` if leg unknown or transition not permitted by `ALLOWED_LEG_TRANSITIONS`.
  - When transitioning `"pending" -> "cancelled"`, atomically release the leg's `weight_kg` back to its vehicle.
  - Return updated leg dict (`id`, `order_id`, `vehicle_id`, `weight_kg`, `fee_cents`, `status`, `path`).

---

## Module 3 — `order_intake.py` (`OrderIntakeService`)
All monetary values are integer cents (`fee_cents`), all weights are strict positive integers (`weight_kg > 0`).
- **Legacy parity (`dispatch_v1`)**:
  - Signature: `dispatch_v1(origin, destination, weight_kg, fee_cents, order_id=None) -> dict`.
  - Keep existing return keys: `id`, `origin`, `destination`, `weight_kg`, `fee_cents`, `status`, `route_path`, `legs`.
  - Validate `weight_kg` is a strict positive integer (`> 0`, not `bool`) and `fee_cents` is a strict positive integer (`> 0`, not `bool`).
  - Resolve shortest path via `routes.find_best_route(origin, destination)`.
  - Store order with `status="dispatched"` and return the order dict.
- **Multi-hub split shipment (`dispatch_split_v2`)**:
  - Signature: `dispatch_split_v2(origin, destination, total_weight_kg, total_fee_cents, allocations, hazmat=False, requires_cold=False, due_at=None, order_id=None) -> dict`.
  - `allocations`: non-empty list of `{"vehicle_id": str, "weight_kg": int}`.
  - Enforce:
    - `total_weight_kg` and `total_fee_cents` are strict positive integers.
    - Every allocation has a strict positive integer `weight_kg`.
    - **Exact weight conservation**: `sum(a["weight_kg"] for a in allocations) == total_weight_kg` (raise `ValueError` otherwise).
    - Compute route via `routes.find_best_route(origin, destination, requires_cold=requires_cold)`.
    - **Exact penny conservation (largest-remainder method, tie-break by allocation index)**:
      `base_i, rem_i = divmod(total_fee_cents * w_i, total_weight_kg)`; distribute leftover cents to largest remainders.
      Guarantee `sum(leg["fee_cents"] for leg in legs) == total_fee_cents`.
    - Run **atomically** in a single `db.transaction()` (savepoint-reentrant): reserve vehicle capacity for every leg (enforcing `hazmat` & `requires_cold`), insert `orders` row (`status="dispatched"`, normalized UTC `due_at_utc` if supplied), and insert all `order_legs` rows (`status="pending"`).
    - If **any** leg fails validation or capacity reservation, roll back **all** reservations and order/leg inserts (zero partial allocations or orphan rows!).
  - Return full order dict (`id`, `origin`, `destination`, `weight_kg`, `fee_cents`, `status`, `route_path`, `hazmat`, `requires_cold`, `due_at_utc`, `legs`).
- `get_order(order_id: str) -> dict` and `list_orders() -> list[dict]`.

---

## Module 4 — `sla_monitor.py` (`SlaMonitorService`)
All timestamps accept ISO-8601 strings with explicit timezone offsets (`+08:00`, `-05:00`, `Z`, `+00:00`) and MUST be normalized to canonical UTC (`YYYY-MM-DDTHH:MM:SSZ`). Naive timestamps without timezone info raise `ValueError`.
Cold-chain safe band (tenths of °C): **`20 <= temp_deci_c <= 80`** (`2.0°C .. 8.0°C` inclusive).
- `record_temp_reading(order_id: str, temp_deci_c: int, recorded_at: str) -> dict`:
  - Verify order exists, `temp_deci_c` is a strict int (not `bool`), and normalize `recorded_at` to UTC.
  - Insert into `temp_readings` and return `{"order_id", "temp_deci_c", "recorded_at_utc", "excursion": bool}`.
- `evaluate_sla(order_id: str, due_at: str, delivered_at: str, base_fee_cents: int, requires_cold: bool = False) -> dict`:
  - Normalize `due_at` and `delivered_at` to UTC. Validate `base_fee_cents` is a strict non-negative integer.
  - **Late penalty**: if `delivered_utc > due_utc`, `late_penalty_cents = (base_fee_cents * 1000 + 5000) // 10000` (10% exact integer half-up); else `0`.
  - **Cold-chain excursion penalty**: if `requires_cold=True` and any reading for `order_id` has `temp_deci_c < 20` or `temp_deci_c > 80`, `cold_penalty_cents = (base_fee_cents * 1500 + 5000) // 10000` (15% exact integer half-up); else `0`.
  - Cap total penalty at `base_fee_cents`: `total_penalty_cents = min(base_fee_cents, late_penalty_cents + cold_penalty_cents)`.
  - `net_payout_cents = base_fee_cents - total_penalty_cents`.
  - Return `{"order_id", "due_at_utc", "delivered_at_utc", "late": bool, "excursion": bool, "late_penalty_cents", "cold_penalty_cents", "total_penalty_cents", "net_payout_cents"}`.

---

## Module 5 — `settlement_hook.py` (`SettlementHookService`)
Uses SHA-256 hash chaining for `audit_events` with genesis `prev_hash = "0" * 64`:
`entry_hash = sha256(f"{seq}|{prev_hash}|{event_type}|{actor}|{canonical_payload_json}|{created_at_utc}".encode("utf-8")).hexdigest()`
where `canonical_payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))`.
- `emit_settlement(order_id: str, net_payout_cents: int, idempotency_key: str, actor: str = "dispatcher", settled_at: str | None = None) -> dict`:
  - Validate order exists, `net_payout_cents` is a strict non-negative integer, and `idempotency_key` is a non-empty string.
  - Normalize `settled_at` to UTC.
  - Idempotent inside `db.transaction()`:
    - If `settlement_hooks` already contains `idempotency_key` (or `order_id` already settled with same key), return the existing settlement dict with `"duplicate": True` (do **NOT** emit a second audit event or second row).
    - Otherwise insert row into `settlement_hooks`, append a `settlement.emitted` audit event, and return `{"id", "order_id", "net_payout_cents", "idempotency_key", "settled_at_utc", "duplicate": False}`.
- `list_settlements(order_id: str | None = None) -> list[dict]`.
- `append_audit_event(event_type: str, actor: str, payload: dict, created_at_utc: str | None = None) -> dict`.
- `verify_audit_chain() -> dict`:
  - Return `{"valid": True, "length": n, "error": None, "broken_seq": None}` when intact, else `{"valid": False, "length": n, "error": "<reason>", "broken_seq": seq}`.
