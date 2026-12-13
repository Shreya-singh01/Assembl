"""The live marketplace: every open team's ranking, balanced as a min-cost flow.

`get_market` ranks candidates for every open project, then solves the
congestion-aware assignment (`app.domain.market`). The result is cached in
process and keyed by a fingerprint of everything it depends on (open
projects, their members, every profile's last change), so it is recomputed
only when the marketplace changes, and at most every TTL seconds otherwise.
"""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass

import anyio

from app.domain.engine import rank_candidates
from app.domain.models import DomainValidationError
from app.domain.market import Assignment, Market, balanced_assignment, demand
from app.domain.scoring import INITIAL_WEIGHTS
from app.services.embedding_store import EmbeddingStore

log = logging.getLogger(__name__)
TTL_S = 600
_cache: dict[str, tuple[float, str, "MarketView"]] = {}


@dataclass
class MarketView:
    market: Market
    assignment: Assignment
    demand: dict[str, int]
    """teams that have each candidate in their independent top 5."""

    def featured_for(self, project_id: str) -> list[str]:
        return self.assignment.featured.get(project_id, [])

    def demand_elsewhere(self, project_id: str, candidate_id: str) -> int:
        own = candidate_id in self.market.ranked(project_id)[:5]
        return self.demand.get(candidate_id, 0) - (1 if own else 0)


def _open_filter() -> dict:
    return {"status": "open", "open_positions": {"$gt": 0}}


async def _fingerprint(db, capacity: int, per_slot: int) -> str:
    h = hashlib.sha256(f"{capacity}:{per_slot}".encode())
    async for p in db.projects.find(_open_filter(), {"open_positions": 1, "members.user_id": 1, "updated_at": 1}).sort("_id", 1):
        h.update(f"{p['_id']}:{p['open_positions']}:{sorted(str(m['user_id']) for m in p['members'])}:"
                 f"{p.get('updated_at')}".encode())
    latest = await db.profiles.find_one({}, {"updated_at": 1}, sort=[("updated_at", -1)])
    h.update(f"{await db.profiles.count_documents({'visible': True})}:{latest and latest.get('updated_at')}".encode())
    return h.hexdigest()


async def build_market(db, store: EmbeddingStore, *, capacity: int, per_slot: int,
                       requests: dict | None = None) -> Market:
    """Rank every open project's pool. If `requests` is given it receives each project's
    RecommendationRequest (used by the offline evaluation to recompute team coverage)."""
    from app.services.recommendations import build_request  # avoid an import cycle

    teams: dict[str, int] = {}
    scores: dict[tuple[str, str], float] = {}
    async for project in db.projects.find(_open_filter()).sort("_id", 1):
        pid = str(project["_id"])
        try:
            request, _ = await build_request(db, store, project)
            result = await anyio.to_thread.run_sync(rank_candidates, request, INITIAL_WEIGHTS)
        except DomainValidationError as exc:   # one inconsistent project must not break every team's balancing
            log.warning("market: skipping project %s (%s)", pid, exc)
            continue
        if requests is not None:
            requests[pid] = request
        teams[pid] = result.open_positions
        for r in result.ranked:
            scores[(pid, r.candidate_id)] = r.score
    return Market(teams=teams, scores=scores, capacity=capacity, per_slot=per_slot)


async def get_market(db, store: EmbeddingStore, *, capacity: int, per_slot: int) -> MarketView:
    key = f"{db.name}:{store.encoder.model_id}"
    fp = await _fingerprint(db, capacity, per_slot)
    hit = _cache.get(key)
    if hit and hit[1] == fp and time.monotonic() - hit[0] < TTL_S:
        return hit[2]
    market = await build_market(db, store, capacity=capacity, per_slot=per_slot)
    assignment = await anyio.to_thread.run_sync(balanced_assignment, market)
    view = MarketView(market=market, assignment=assignment, demand=demand(market))
    _cache[key] = (time.monotonic(), fp, view)
    return view


def clear_cache() -> None:
    _cache.clear()
