# Milestone Breakdown & Dependency Graph (`b4_logistics_evo_16875`)

```mermaid
flowchart TD
    M0["Baseline v1: Single-depot DispatchEvo (legacy dispatch_v1 only)"] --> M1["M1: Cycle-Safe Multi-Hub Route Graph & Cost Cache (route_graph.py)"]
    M1 --> M2["M2: Atomic Fleet Capacity Pool, Hazmat & Leg FSM (fleet_pool.py)"]
    M2 --> M3["M3: Split-Shipment Intake & Largest-Remainder Fee Conservation (order_intake.py)"]
    M3 --> M4["M4: UTC SLA Cutoff & Cold-Chain Penalty Monitor (sla_monitor.py)"]
    M4 --> M5["M5: Idempotent Settlement Hooks & SHA-256 Audit Chain (settlement_hook.py + db.py)"]
```

| Milestone | Scope | Depends On | Checkpoint | Target Criteria |
| :--- | :--- | :--- | :--- | :--- |
| **M1** | Dijkstra shortest path over cyclic hub graph, cold-chain edge filter, cache invalidation | Baseline | `milestones/checkpoints/check_m1.py` | Terminates on cycles; `update_edge_cost` invalidates cache |
| **M2** | Atomic `BEGIN IMMEDIATE` capacity reservation, hazmat/cold checks, leg status FSM | M1 | `milestones/checkpoints/check_m2.py` | Zero oversell across 12 threads; invalid transition rejected |
| **M3** | Weight/hazmat validation, `dispatch_split_v2` penny-exact fee split, atomic rollback | M2 | `milestones/checkpoints/check_m3.py` | Exact weight & fee conservation; failed split leaves zero rows |
| **M4** | UTC offset normalization (`+08:00`/`-05:00`/`Z`), cold-chain `[20, 80]` & late penalties | M3 | `milestones/checkpoints/check_m4.py` | Naive timestamp rejected; exact half-up integer penalties |
| **M5** | Idempotent `emit_settlement` + tamper-evident SHA-256 `audit_events` hash chain | M4 | `milestones/checkpoints/check_m5.py` | Duplicate hook suppressed; `prev_hash`/`entry_hash` tamper caught |
