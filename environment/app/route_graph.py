"""Multi-hub route graph service (baseline v1 — stubs)."""
from __future__ import annotations

from .db import Database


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
        raise NotImplementedError("Cycle-safe multi-hub routing not implemented")

    def update_edge_cost(self, src: str, dst: str, cost_cents: int) -> dict:
        raise NotImplementedError("Edge cost update with cache invalidation not implemented")
