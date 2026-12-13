"""Congestion-aware recommendation across all open teams (contribution C3).

Ranking each team independently features the same strong candidates to many
teams at once: they receive many invitations but can join only one, while
able candidates further down are never shown. We treat the whole marketplace
as a weighted bipartite graph (open teams x eligible candidates, edge weight =
the team-specific ranking score) and choose the *featured* edges as a
maximum-cardinality, maximum-weight b-matching, solved exactly as a min-cost
flow:

    source --(slots_p * L)--> team p --(1, cost -score)--> candidate c --(q_c)--> sink

* each team p may feature up to L candidates per open slot;
* each candidate c is featured to at most q_c teams;
* among all assignments featuring the most (team, candidate) pairs, the one
  with the largest total score is returned.

With enough candidate capacity the result equals every team's independent
top-L list, so balancing only changes anything where teams actually compete.
Scores are never altered: the featured set only re-orders each team's list.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Mapping

import networkx as nx

SCALE = 10_000  # integer costs for the network-simplex solver


@dataclass(frozen=True)
class Market:
    teams: Mapping[str, int]
    """open slots per team (project id)."""
    scores: Mapping[tuple[str, str], float]
    """ranking score per eligible (team, candidate) pair."""
    capacity: int | Mapping[str, int] = 2
    per_slot: int = 3

    def cap(self, candidate: str) -> int:
        return self.capacity if isinstance(self.capacity, int) else self.capacity.get(candidate, 2)

    def quota(self, team: str) -> int:
        return max(0, self.teams.get(team, 0)) * self.per_slot

    @property
    def candidates(self) -> list[str]:
        return sorted({c for _, c in self.scores})

    def ranked(self, team: str) -> list[str]:
        """The team's candidates by score (ties broken by id), i.e. independent order."""
        pairs = [(c, s) for (p, c), s in self.scores.items() if p == team]
        return [c for c, _ in sorted(pairs, key=lambda x: (-x[1], x[0]))]


@dataclass
class Assignment:
    featured: dict[str, list[str]]
    """per team, featured candidates in score order."""
    load: dict[str, int] = field(default_factory=dict)
    """how many teams each candidate is featured to."""


def _finish(market: Market, chosen: dict[str, list[str]]) -> Assignment:
    featured = {p: sorted(cs, key=lambda c: (-market.scores[(p, c)], c)) for p, cs in chosen.items()}
    load = Counter(c for cs in featured.values() for c in cs)
    return Assignment(featured={p: featured.get(p, []) for p in sorted(market.teams)}, load=dict(load))


def independent_topk(market: Market) -> Assignment:
    """Today's behaviour: every team features its own top L x slots."""
    return _finish(market, {p: market.ranked(p)[: market.quota(p)] for p in market.teams})


def balanced_assignment(market: Market) -> Assignment:
    g = nx.DiGraph()
    g.add_node("s")
    g.add_node("t")
    for p in sorted(market.teams):
        if market.quota(p) > 0:
            g.add_edge("s", ("p", p), capacity=market.quota(p), weight=0)
    for (p, c) in sorted(market.scores):
        if market.quota(p) > 0 and market.cap(c) > 0:
            g.add_edge(("p", p), ("c", c), capacity=1, weight=-round(market.scores[(p, c)] * SCALE))
    for c in market.candidates:
        if market.cap(c) > 0 and g.has_node(("c", c)):
            g.add_edge(("c", c), "t", capacity=market.cap(c), weight=0)
    chosen: dict[str, list[str]] = defaultdict(list)
    if g.number_of_edges():
        flow = nx.max_flow_min_cost(g, "s", "t")
        for p in market.teams:
            for node, f in flow.get(("p", p), {}).items():
                if f > 0:
                    chosen[p].append(node[1])
    return _finish(market, chosen)


def demand(market: Market, top: int = 5) -> dict[str, int]:
    """How many teams have each candidate in their independent top-`top`."""
    return dict(Counter(c for p in market.teams if market.teams[p] > 0 for c in market.ranked(p)[:top]))


# ---------------------------------------------------------------------------
# metrics
# ---------------------------------------------------------------------------

def gini(values: list[float]) -> float:
    """Gini coefficient of non-negative values (0 = equal exposure, ->1 = concentrated)."""
    xs = sorted(values)
    n, total = len(xs), sum(xs)
    if n == 0 or total == 0:
        return 0.0
    cum = sum((i + 1) * x for i, x in enumerate(xs))
    return (2 * cum) / (n * total) - (n + 1) / n


def welfare(market: Market, a: Assignment) -> float:
    return sum(market.scores[(p, c)] for p, cs in a.featured.items() for c in cs)


def metrics(market: Market, a: Assignment) -> dict[str, float]:
    pool = market.candidates
    exposure = [a.load.get(c, 0) for c in pool]
    return {
        "exposure_gini": gini(exposure),
        "pool_reach": (sum(1 for x in exposure if x > 0) / len(pool)) if pool else 0.0,
        "max_load": max(exposure, default=0),
        "welfare": welfare(market, a),
        "featured_pairs": sum(len(cs) for cs in a.featured.values()),
    }


def price_of_balance(market: Market, balanced: Assignment, independent: Assignment) -> float:
    """Relative loss in total featured score per featured pair, versus independent top-L.

    Compared per pair, because balancing can feature *more* pairs (teams with
    small pools get candidates the stars no longer crowd out)."""
    wi, wb = welfare(market, independent), welfare(market, balanced)
    ni = sum(len(cs) for cs in independent.featured.values())
    nb = sum(len(cs) for cs in balanced.featured.values())
    if not ni or not nb or not wi:
        return 0.0
    return 1 - (wb / nb) / (wi / ni)
