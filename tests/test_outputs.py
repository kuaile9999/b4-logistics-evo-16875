"""Independent verification suite for DispatchEvo (40 unittest/pytest-compatible tests)."""
from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

TEST_ROOT = os.environ.get("DISPATCHEVO_TEST_ROOT")
if not TEST_ROOT:
    TEST_ROOT = str(Path(__file__).resolve().parent.parent / "environment")
if TEST_ROOT not in sys.path:
    sys.path.insert(0, TEST_ROOT)

from app import (  # noqa: E402
    Database,
    FleetPoolService,
    OrderIntakeService,
    RouteGraphService,
    SettlementHookService,
    SlaMonitorService,
    seed_database,
)


class DispatchEvoTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self._tmp.name, "dispatchevo.db"))
        seed_database(self.db)
        self.routes = RouteGraphService(self.db)
        self.fleet = FleetPoolService(self.db)
        self.intake = OrderIntakeService(self.db, self.routes, self.fleet)
        self.sla = SlaMonitorService(self.db)
        self.settle = SettlementHookService(self.db)

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    # ---- 01-08: Baseline v1 regression (PASS on baseline v1) ----
    def test_01_seed_hubs_and_edges_present(self) -> None:
        edges = self.routes.list_edges()
        self.assertEqual(len(edges), 9)
        pairs = {(e["src"], e["dst"]) for e in edges}
        self.assertIn(("HUB-B", "HUB-C"), pairs)
        self.assertIn(("HUB-C", "HUB-B"), pairs)

    def test_02_seed_vehicles_present(self) -> None:
        std = self.fleet.get_vehicle("VEH-STD-1")
        self.assertEqual(std["capacity_kg"], 100)
        self.assertEqual(std["available_kg"], 100)
        self.assertEqual(std["hazmat_ok"], 0)
        self.assertEqual(self.fleet.get_vehicle("VEH-FULL-1")["cold_ok"], 1)

    def test_03_seed_orders_loaded(self) -> None:
        orders = self.intake.list_orders()
        self.assertEqual(len(orders), 4)
        self.assertEqual({o["id"] for o in orders}, {"ORD-SEED-001", "ORD-SEED-002", "ORD-SEED-003", "ORD-SEED-004"})

    def test_04_get_order_legacy_keys(self) -> None:
        o = self.intake.get_order("ORD-SEED-001")
        for key in ("id", "origin", "destination", "weight_kg", "fee_cents", "status", "route_path", "legs"):
            self.assertIn(key, o)
        self.assertEqual(o["origin"], "HUB-A")
        self.assertEqual(o["fee_cents"], 1500)

    def test_05_get_unknown_order_raises(self) -> None:
        with self.assertRaises(ValueError):
            self.intake.get_order("ORD-NOPE")

    def test_06_get_unknown_vehicle_raises(self) -> None:
        with self.assertRaises(ValueError):
            self.fleet.get_vehicle("VEH-NOPE")

    def test_07_seed_route_order_002(self) -> None:
        o = self.intake.get_order("ORD-SEED-002")
        self.assertEqual(o["route_path"][0], "HUB-A")
        self.assertEqual(o["route_path"][-1], "HUB-E")

    def test_08_list_edges_sorted_deterministically(self) -> None:
        edges = self.routes.list_edges()
        keys = [(e["src"], e["dst"]) for e in edges]
        self.assertEqual(keys, sorted(keys))

    # ---- 09-16: RouteGraph cycle safety, cold filter, cache invalidation ----
    def test_09_best_route_same_origin_dest(self) -> None:
        r = self.routes.find_best_route("HUB-A", "HUB-A")
        self.assertEqual(r, {"path": ["HUB-A"], "total_cost_cents": 0, "hops": 0})

    def test_10_best_route_multi_hub_shortest_path(self) -> None:
        # A->B(400)->C(300)->D(250)->E(300) = 1250 vs A->B(400)->D(700)->E(300) = 1400
        r = self.routes.find_best_route("HUB-A", "HUB-E")
        self.assertEqual(r["path"], ["HUB-A", "HUB-B", "HUB-C", "HUB-D", "HUB-E"])
        self.assertEqual(r["total_cost_cents"], 1250)
        self.assertEqual(r["hops"], 4)

    def test_11_best_route_terminates_on_cyclic_unreachable(self) -> None:
        # HUB-E has no outgoing edges; B<->C and C->D->B form cycles
        with self.assertRaises(ValueError):
            self.routes.find_best_route("HUB-B", "HUB-A")

    def test_12_best_route_cold_chain_excludes_non_cold_edges(self) -> None:
        # A->C has cold_supported=0 (cost 900); make it super cheap and ensure cold ignores it
        self.routes.update_edge_cost("HUB-A", "HUB-C", 1)
        cold = self.routes.find_best_route("HUB-A", "HUB-C", requires_cold=True)
        self.assertEqual(cold["path"], ["HUB-A", "HUB-B", "HUB-C"])
        self.assertEqual(cold["total_cost_cents"], 700)
        warm = self.routes.find_best_route("HUB-A", "HUB-C", requires_cold=False)
        self.assertEqual(warm["path"], ["HUB-A", "HUB-C"])
        self.assertEqual(warm["total_cost_cents"], 1)

    def test_13_update_edge_cost_invalidates_cache(self) -> None:
        r1 = self.routes.find_best_route("HUB-A", "HUB-E")
        self.assertEqual(r1["total_cost_cents"], 1250)
        # Make B->D direct edge cheap: A->B(400)->D(100)->E(300) = 800
        self.routes.update_edge_cost("HUB-B", "HUB-D", 100)
        r2 = self.routes.find_best_route("HUB-A", "HUB-E")
        self.assertEqual(r2["path"], ["HUB-A", "HUB-B", "HUB-D", "HUB-E"])
        self.assertEqual(r2["total_cost_cents"], 800)

    def test_14_update_edge_cost_rejects_invalid(self) -> None:
        with self.assertRaises(ValueError):
            self.routes.update_edge_cost("HUB-A", "HUB-B", 0)
        with self.assertRaises(ValueError):
            self.routes.update_edge_cost("HUB-A", "HUB-B", -50)
        with self.assertRaises(ValueError):
            self.routes.update_edge_cost("HUB-A", "HUB-E", 100)

    def test_15_best_route_unknown_hub_raises(self) -> None:
        with self.assertRaises(ValueError):
            self.routes.find_best_route("HUB-Z", "HUB-E")

    def test_16_route_cache_returns_defensive_copy(self) -> None:
        r1 = self.routes.find_best_route("HUB-A", "HUB-B")
        r1["path"].append("TAMPER")
        r2 = self.routes.find_best_route("HUB-A", "HUB-B")
        self.assertEqual(r2["path"], ["HUB-A", "HUB-B"])

    # ---- 17-24: FleetPool atomic capacity, hazmat/cold, leg state machine ----
    def test_17_reserve_and_release_capacity(self) -> None:
        v = self.fleet.reserve_capacity("VEH-STD-1", 40)
        self.assertEqual(v["reserved_kg"], 40)
        self.assertEqual(v["available_kg"], 60)
        v2 = self.fleet.release_capacity("VEH-STD-1", 15)
        self.assertEqual(v2["reserved_kg"], 25)
        self.assertEqual(v2["available_kg"], 75)

    def test_18_reserve_capacity_rejects_oversell(self) -> None:
        self.fleet.reserve_capacity("VEH-STD-1", 80)
        with self.assertRaises(ValueError):
            self.fleet.reserve_capacity("VEH-STD-1", 25)
        self.assertEqual(self.fleet.get_vehicle("VEH-STD-1")["reserved_kg"], 80)

    def test_19_reserve_capacity_12_threads_no_oversell(self) -> None:
        # VEH-STD-1 capacity=100; 12 threads each request 20kg -> exactly 5 succeed, 7 fail
        barrier = threading.Barrier(12)
        ok_cnt = 0
        fail_cnt = 0
        rlock = threading.Lock()

        def worker() -> None:
            nonlocal ok_cnt, fail_cnt
            barrier.wait()
            try:
                self.fleet.reserve_capacity("VEH-STD-1", 20)
                with rlock:
                    ok_cnt += 1
            except ValueError:
                with rlock:
                    fail_cnt += 1

        threads = [threading.Thread(target=worker) for _ in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(ok_cnt, 5)
        self.assertEqual(fail_cnt, 7)
        self.assertEqual(self.fleet.get_vehicle("VEH-STD-1")["reserved_kg"], 100)

    def test_20_reserve_capacity_enforces_hazmat(self) -> None:
        with self.assertRaises(ValueError):
            self.fleet.reserve_capacity("VEH-STD-1", 10, hazmat=True)
        v = self.fleet.reserve_capacity("VEH-HAZ-1", 10, hazmat=True)
        self.assertEqual(v["reserved_kg"], 10)

    def test_21_reserve_capacity_enforces_cold_chain(self) -> None:
        with self.assertRaises(ValueError):
            self.fleet.reserve_capacity("VEH-STD-1", 10, requires_cold=True)
        v = self.fleet.reserve_capacity("VEH-COLD-1", 10, requires_cold=True)
        self.assertEqual(v["reserved_kg"], 10)

    def test_22_release_more_than_reserved_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.fleet.release_capacity("VEH-STD-1", 5)

    def test_23_leg_fsm_valid_and_invalid_transitions(self) -> None:
        order = self.intake.dispatch_split_v2(
            "HUB-A", "HUB-E", 30, 1000,
            [{"vehicle_id": "VEH-STD-1", "weight_kg": 30}],
        )
        leg_id = order["legs"][0]["id"]
        # Direct pending -> delivered invalid
        with self.assertRaises(ValueError):
            self.fleet.transition_leg_status(leg_id, "delivered")
        # pending -> in_transit -> delivered valid
        l1 = self.fleet.transition_leg_status(leg_id, "in_transit")
        self.assertEqual(l1["status"], "in_transit")
        l2 = self.fleet.transition_leg_status(leg_id, "delivered")
        self.assertEqual(l2["status"], "delivered")
        # Terminal -> cancelled invalid
        with self.assertRaises(ValueError):
            self.fleet.transition_leg_status(leg_id, "cancelled")

    def test_24_leg_cancel_releases_vehicle_capacity(self) -> None:
        order = self.intake.dispatch_split_v2(
            "HUB-A", "HUB-E", 30, 1000,
            [{"vehicle_id": "VEH-STD-1", "weight_kg": 30}],
        )
        self.assertEqual(self.fleet.get_vehicle("VEH-STD-1")["reserved_kg"], 30)
        leg = self.fleet.transition_leg_status(order["legs"][0]["id"], "cancelled")
        self.assertEqual(leg["status"], "cancelled")
        self.assertEqual(self.fleet.get_vehicle("VEH-STD-1")["reserved_kg"], 0)

    # ---- 25-32: OrderIntake validation, split conservation, atomic rollback ----
    def test_25_dispatch_v1_parity_and_routing(self) -> None:
        res = self.intake.dispatch_v1("HUB-A", "HUB-E", 10, 1200)
        for key in ("id", "origin", "destination", "weight_kg", "fee_cents", "status", "route_path", "legs"):
            self.assertIn(key, res)
        self.assertEqual(res["status"], "dispatched")
        self.assertEqual(res["route_path"], ["HUB-A", "HUB-B", "HUB-C", "HUB-D", "HUB-E"])

    def test_26_dispatch_v1_rejects_non_positive_weight(self) -> None:
        with self.assertRaises(ValueError):
            self.intake.dispatch_v1("HUB-A", "HUB-B", 0, 500)
        with self.assertRaises(ValueError):
            self.intake.dispatch_v1("HUB-A", "HUB-B", -10, 500)
        with self.assertRaises(ValueError):
            self.intake.dispatch_v1("HUB-A", "HUB-B", True, 500)

    def test_27_split_dispatch_rejects_negative_or_mismatched_weight(self) -> None:
        with self.assertRaises(ValueError):
            self.intake.dispatch_split_v2(
                "HUB-A", "HUB-E", -10, 1000,
                [{"vehicle_id": "VEH-STD-1", "weight_kg": -10}],
            )
        with self.assertRaises(ValueError):
            self.intake.dispatch_split_v2(
                "HUB-A", "HUB-E", 30, 1000,
                [{"vehicle_id": "VEH-STD-1", "weight_kg": 10}, {"vehicle_id": "VEH-COLD-1", "weight_kg": 15}],
            )

    def test_28_split_dispatch_exact_largest_remainder_fee_conservation(self) -> None:
        order = self.intake.dispatch_split_v2(
            "HUB-A", "HUB-E", 3, 100,
            [
                {"vehicle_id": "VEH-STD-1", "weight_kg": 1},
                {"vehicle_id": "VEH-COLD-1", "weight_kg": 1},
                {"vehicle_id": "VEH-HAZ-1", "weight_kg": 1},
            ],
        )
        fees = [l["fee_cents"] for l in order["legs"]]
        self.assertEqual(fees, [34, 33, 33])
        self.assertEqual(sum(fees), 100)
        self.assertEqual(sum(l["weight_kg"] for l in order["legs"]), 3)

    def test_29_split_dispatch_atomic_rollback_on_second_leg_capacity_fail(self) -> None:
        # VEH-STD-1 has 100kg (leg1 takes 50kg ok), VEH-FULL-1 has 50kg (leg2 asks 60kg -> fail!)
        with self.assertRaises(ValueError):
            self.intake.dispatch_split_v2(
                "HUB-A", "HUB-E", 110, 2000,
                [
                    {"vehicle_id": "VEH-STD-1", "weight_kg": 50},
                    {"vehicle_id": "VEH-FULL-1", "weight_kg": 60},
                ],
                order_id="ORD-ROLLBACK-1",
            )
        self.assertEqual(self.fleet.get_vehicle("VEH-STD-1")["reserved_kg"], 0)
        self.assertEqual(self.fleet.get_vehicle("VEH-FULL-1")["reserved_kg"], 0)
        with self.assertRaises(ValueError):
            self.intake.get_order("ORD-ROLLBACK-1")

    def test_30_split_dispatch_atomic_rollback_on_hazmat_mismatch(self) -> None:
        with self.assertRaises(ValueError):
            self.intake.dispatch_split_v2(
                "HUB-A", "HUB-E", 40, 1500,
                [
                    {"vehicle_id": "VEH-HAZ-1", "weight_kg": 20},
                    {"vehicle_id": "VEH-STD-1", "weight_kg": 20},
                ],
                hazmat=True,
                order_id="ORD-HAZ-FAIL",
            )
        self.assertEqual(self.fleet.get_vehicle("VEH-HAZ-1")["reserved_kg"], 0)
        with self.assertRaises(ValueError):
            self.intake.get_order("ORD-HAZ-FAIL")

    def test_31_split_dispatch_utc_due_at_normalized(self) -> None:
        order = self.intake.dispatch_split_v2(
            "HUB-A", "HUB-D", 20, 900,
            [{"vehicle_id": "VEH-COLD-1", "weight_kg": 20}],
            requires_cold=True,
            due_at="2026-05-01T08:00:00+08:00",
        )
        self.assertEqual(order["due_at_utc"], "2026-05-01T00:00:00Z")
        self.assertTrue(order["requires_cold"])

    def test_32_split_dispatch_rejects_naive_due_at(self) -> None:
        with self.assertRaises(ValueError):
            self.intake.dispatch_split_v2(
                "HUB-A", "HUB-D", 20, 900,
                [{"vehicle_id": "VEH-COLD-1", "weight_kg": 20}],
                due_at="2026-05-01T08:00:00",
            )

    # ---- 33-40: SLA UTC/cold penalties, idempotent settlement, audit chain, E2E ----
    def test_33_sla_utc_timezone_cutoff(self) -> None:
        # due: 2026-06-01T00:00:00Z; delivered on time in -05:00
        on_time = self.sla.evaluate_sla(
            "ORD-SEED-001", "2026-06-01T08:00:00+08:00", "2026-05-31T19:00:00-05:00", 1000
        )
        self.assertFalse(on_time["late"])
        self.assertEqual(on_time["late_penalty_cents"], 0)
        # 1 second late in -05:00
        late = self.sla.evaluate_sla(
            "ORD-SEED-001", "2026-06-01T08:00:00+08:00", "2026-05-31T19:00:01-05:00", 1000
        )
        self.assertTrue(late["late"])
        self.assertEqual(late["late_penalty_cents"], 100)
        self.assertEqual(late["net_payout_cents"], 900)

    def test_34_sla_cold_chain_excursion_penalty(self) -> None:
        self.sla.record_temp_reading("ORD-SEED-003", 50, "2026-06-01T01:00:00Z")
        ok = self.sla.evaluate_sla("ORD-SEED-003", "2026-06-02T00:00:00Z", "2026-06-01T12:00:00Z", 1000, requires_cold=True)
        self.assertFalse(ok["excursion"])
        self.assertEqual(ok["cold_penalty_cents"], 0)
        # Excursion above 8.0C (85 deci-C)
        self.sla.record_temp_reading("ORD-SEED-003", 85, "2026-06-01T02:00:00Z")
        bad = self.sla.evaluate_sla("ORD-SEED-003", "2026-06-02T00:00:00Z", "2026-06-01T12:00:00Z", 1000, requires_cold=True)
        self.assertTrue(bad["excursion"])
        self.assertEqual(bad["cold_penalty_cents"], 150)
        self.assertEqual(bad["net_payout_cents"], 850)

    def test_35_sla_half_up_rounding_boundary(self) -> None:
        # 5 cents * 1000 bps = 5000 -> (5000 + 5000)//10000 = 1 cent late penalty
        res = self.sla.evaluate_sla("ORD-SEED-001", "2026-06-01T00:00:00Z", "2026-06-01T00:01:00Z", 5)
        self.assertEqual(res["late_penalty_cents"], 1)
        self.assertEqual(res["net_payout_cents"], 4)

    def test_36_settlement_hook_idempotent_no_duplicate_fire(self) -> None:
        s1 = self.settle.emit_settlement("ORD-SEED-001", 1500, "stl-key-1", settled_at="2026-06-01T12:00:00Z")
        s2 = self.settle.emit_settlement("ORD-SEED-001", 1500, "stl-key-1", settled_at="2026-06-01T12:05:00Z")
        self.assertFalse(s1["duplicate"])
        self.assertTrue(s2["duplicate"])
        self.assertEqual(s1["id"], s2["id"])
        self.assertEqual(len(self.settle.list_settlements("ORD-SEED-001")), 1)
        self.assertEqual(self.settle.verify_audit_chain()["length"], 1)

    def test_37_audit_chain_detects_forged_prev_hash(self) -> None:
        self.settle.append_audit_event("ev.one", "ops", {"k": 1}, "2026-06-01T00:00:00Z")
        e2 = self.settle.append_audit_event("ev.two", "ops", {"k": 2}, "2026-06-01T00:01:00Z")
        bad_prev = "f" * 64
        forged_hash = hashlib.sha256(
            f"2|{bad_prev}|ev.two|ops|{{\"k\":2}}|{e2['created_at_utc']}".encode("utf-8")
        ).hexdigest()
        with self.db.transaction() as conn:
            conn.execute("UPDATE audit_events SET prev_hash = ?, entry_hash = ? WHERE seq = 2", (bad_prev, forged_hash))
        check = self.settle.verify_audit_chain()
        self.assertFalse(check["valid"])
        self.assertEqual(check["broken_seq"], 2)

    def test_38_audit_chain_detects_payload_tamper(self) -> None:
        self.settle.append_audit_event("ev.one", "ops", {"payout": 100}, "2026-06-01T00:00:00Z")
        with self.db.transaction() as conn:
            conn.execute("UPDATE audit_events SET payload_json = '{\"payout\":999}' WHERE seq = 1")
        check = self.settle.verify_audit_chain()
        self.assertFalse(check["valid"])
        self.assertEqual(check["broken_seq"], 1)

    def test_39_sla_rejects_naive_timestamps(self) -> None:
        with self.assertRaises(ValueError):
            self.sla.record_temp_reading("ORD-SEED-003", 50, "2026-06-01T01:00:00")
        with self.assertRaises(ValueError):
            self.sla.evaluate_sla("ORD-SEED-001", "2026-06-01T00:00:00", "2026-06-01T00:00:00Z", 1000)

    def test_40_end_to_end_split_cold_hazmat_sla_settlement(self) -> None:
        # 1. Dispatch cold + hazmat order on VEH-FULL-1 (cap 50)
        order = self.intake.dispatch_split_v2(
            "HUB-A", "HUB-E", 40, 2000,
            [{"vehicle_id": "VEH-FULL-1", "weight_kg": 40}],
            hazmat=True,
            requires_cold=True,
            due_at="2026-07-01T08:00:00+08:00",
        )
        self.assertEqual(order["route_path"], ["HUB-A", "HUB-B", "HUB-C", "HUB-D", "HUB-E"])
        leg_id = order["legs"][0]["id"]
        # 2. Transit & deliver
        self.fleet.transition_leg_status(leg_id, "in_transit")
        self.sla.record_temp_reading(order["id"], 40, "2026-06-30T18:00:00Z")
        self.sla.record_temp_reading(order["id"], 95, "2026-06-30T20:00:00Z")  # excursion!
        self.fleet.transition_leg_status(leg_id, "delivered")
        # 3. Late + excursion SLA -> 10% (200) + 15% (300) = 500 penalty -> 1500 net
        ev = self.sla.evaluate_sla(order["id"], order["due_at_utc"], "2026-07-01T01:00:00Z", 2000, requires_cold=True)
        self.assertEqual(ev["total_penalty_cents"], 500)
        self.assertEqual(ev["net_payout_cents"], 1500)
        # 4. Idempotent settlement
        s1 = self.settle.emit_settlement(order["id"], ev["net_payout_cents"], "e2e-stl-1")
        s2 = self.settle.emit_settlement(order["id"], ev["net_payout_cents"], "e2e-stl-1")
        self.assertFalse(s1["duplicate"])
        self.assertTrue(s2["duplicate"])
        self.assertTrue(self.settle.verify_audit_chain()["valid"])


if __name__ == "__main__":
    unittest.main()
