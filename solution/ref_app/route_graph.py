"""Multi-hub route graph service with cycle-safe Dijkstra and cost cache (reference)."""
from __future__ import annotations

import heapq

from .db import Database, is_strict_int


class RouteGraphService:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._cache: dict[tuple[str, str, bool], dict] = {}

    def list_edges(self) -> list[dict]:
        with self.db.lock:
            rows = self.db.conn.execute(
                "SELECT src, dst, cost_cents, cold_supported FROM hub_edges ORDER BY src, dst"
            ).fetchall()
        return [dict(r) for r in rows]

    def find_best_route(self, origin: str, destination: str, requires_cold: bool = False) -> dict:
        key = (origin, destination, bool(requires_cold))
        with self.db.lock:
            cached = self._cache.get(key)
            if cached is not None:
                return {"path": list(cached["path"]), "total_cost_cents": cached["total_cost_cents"], "hops": cached["hops"]}
            hub_rows = self.db.conn.execute("SELECT id FROM hubs").fetchall()
            hubs = {r["id"] for r in hub_rows}
            if origin not in hubs or destination not in hubs:
                raise ValueError(f"Unknown hub in route request: {origin} -> {destination}")
            if origin == destination:
                res = {"path": [origin], "total_cost_cents": 0, "hops": 0}
                self._cache[key] = res
                return {"path": list(res["path"]), "total_cost_cents": 0, "hops": 0}
            edge_rows = self.db.conn.execute(
                "SELECT src, dst, cost_cents, cold_supported FROM hub_edges ORDER BY src, dst"
            ).fetchall()

        adj: dict[str, list[tuple[str, int]]] = {}
        for r in edge_rows:
            if requires_cold and int(r["cold_supported"]) != 1:
                continue
            adj.setdefault(r["src"], []).append((r["dst"], int(r["cost_cents"])))

        heap: list[tuple[int, list[str]]] = [(0, [origin])]
        visited: set[str] = set()
        steps = 0
        max_steps = 500
        while heap:
            steps += 1
            if steps > max_steps:
                raise RuntimeError("cycle_loop_detected")
            cost, path = heapq.heappop(heap)
            node = path[-1]
            if node in visited:
                continue
            visited.add(node)
            if node == destination:
                res = {"path": path, "total_cost_cents": cost, "hops": len(path) - 1}
                with self.db.lock:
                    self._cache[key] = res
                return {"path": list(path), "total_cost_cents": cost, "hops": len(path) - 1}
            for nxt, edge_cost in adj.get(node, []):
                if nxt not in visited:
                    heapq.heappush(heap, (cost + edge_cost, path + [nxt]))

        raise ValueError(f"No route available from {origin} to {destination} (requires_cold={requires_cold})")

    def update_edge_cost(self, src: str, dst: str, cost_cents: int) -> dict:
        if not is_strict_int(cost_cents) or cost_cents <= 0:
            raise ValueError("cost_cents must be a positive integer")
        with self.db.transaction() as conn:
            cur = conn.execute(
                "UPDATE hub_edges SET cost_cents = ? WHERE src = ? AND dst = ?",
                (cost_cents, src, dst),
            )
            if cur.rowcount == 0:
                raise ValueError(f"Unknown edge: {src} -> {dst}")
            self._cache.clear()
        return {"src": src, "dst": dst, "cost_cents": cost_cents}
