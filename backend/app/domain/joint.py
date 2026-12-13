"""Joint completion of several open positions with a (1 - 1/e) guarantee.

Ranking candidates one at a time (Section 4.4) does not account for overlap
between them: two highly ranked candidates may fill the same gap. Here the team
chooses a *set* S of k candidates maximising

    F(S) = Coverage(T u S) + (lam / k) * sum_{c in S} q(c)

where q(c) in [0, 1] is the candidate's non-coverage quality (semantic
relevance, role fit, availability, commitment; the same features and weights
as the ranking, renormalised without f_gap).

Why greedy is near-optimal: for every requirement s,
C_s(S) = max_{u in S} min(1, p_us / r_s) is a maximum of non-negative values,
hence monotone submodular; Coverage is a non-negative weighted sum of these, and
adding the non-negative modular term keeps F monotone submodular. Greedy
selection of k elements therefore attains at least (1 - 1/e) ~ 63% of the
optimal F (Nemhauser, Wolsey and Fisher, 1978). `exact_complete` enumerates all
sets for small pools so the ratio can be measured.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from math import comb
from typing import Mapping, Sequence

from .coverage import EPS, team_coverage
from .engine import rank_candidates
from .models import RecommendationRequest, StudentProfile
from .scoring import INITIAL_WEIGHTS, NoActiveFeatures, renormalize

QUALITY_FEATURES = ("sem", "role", "avail", "work")
MAX_EXACT_SETS = 250_000


@dataclass(frozen=True)
class Pick:
    candidate_id: str
    step: int
    added_coverage: float
    """Coverage added at the moment this candidate was chosen (after earlier picks)."""
    quality: float


@dataclass(frozen=True)
class JointResult:
    status: str  # "ok" | "team_full" | "no_eligible_candidates"
    k: int
    lam: float
    picks: tuple[Pick, ...]
    coverage_before: float
    coverage_after: float
    objective: float
    redundant: tuple[str, ...]
    """Chosen candidates whose coverage is fully duplicated by the others in the set
    (removing them would not lower Coverage) even though alone they would add some."""

    @property
    def candidate_ids(self) -> list[str]:
        return [p.candidate_id for p in self.picks]


@dataclass(frozen=True)
class _Pool:
    request: RecommendationRequest
    eligible: tuple[StudentProfile, ...]
    quality: dict[str, float]
    ranked_ids: list[str]
    open_positions: int
    status: str


def _pool(request: RecommendationRequest, weights: Mapping[str, float]) -> _Pool:
    """Eligibility, features and the one-at-a-time ranking, from the existing engine."""
    res = rank_candidates(request, weights, require_unit_sum=False)
    by_id = {c.user_id: c for c in request.candidates}
    eligible = tuple(by_id[r.candidate_id] for r in res.ranked)
    qweights = {k: w for k, w in weights.items() if k in QUALITY_FEATURES}
    quality: dict[str, float] = {}
    for r in res.ranked:
        available = {k for k in QUALITY_FEATURES if r.features[k].value is not None}
        try:
            active = renormalize(qweights, available)
        except NoActiveFeatures:
            active = {}
        quality[r.candidate_id] = sum(w * (r.features[k].value or 0.0) for k, w in active.items())
    return _Pool(request, eligible, quality, [r.candidate_id for r in res.ranked], res.open_positions, res.status)


def _objective(pool: _Pool, chosen: Sequence[StudentProfile], k: int, lam: float) -> float:
    cov = team_coverage(pool.request.project.requirements, [*pool.request.team, *chosen]).overall
    return cov + (lam / k) * sum(pool.quality[c.user_id] for c in chosen)


def _redundant(pool: _Pool, chosen: Sequence[StudentProfile]) -> tuple[str, ...]:
    reqs, team = pool.request.project.requirements, pool.request.team
    base = team_coverage(reqs, team).overall
    full = team_coverage(reqs, [*team, *chosen]).overall
    out = []
    for c in chosen:
        alone = team_coverage(reqs, [*team, c]).overall - base
        without = team_coverage(reqs, [*team, *(x for x in chosen if x is not c)]).overall
        if alone > EPS and full - without <= EPS:
            out.append(c.user_id)
    return tuple(out)


def _result(pool: _Pool, chosen: Sequence[StudentProfile], k: int, lam: float, steps: list[Pick]) -> JointResult:
    reqs, team = pool.request.project.requirements, pool.request.team
    return JointResult(
        status="ok", k=k, lam=lam, picks=tuple(steps),
        coverage_before=team_coverage(reqs, team).overall,
        coverage_after=team_coverage(reqs, [*team, *chosen]).overall,
        objective=_objective(pool, chosen, k, lam),
        redundant=_redundant(pool, chosen),
    )


def _empty(pool: _Pool, k: int, lam: float) -> JointResult:
    cov = team_coverage(pool.request.project.requirements, pool.request.team).overall
    status = "team_full" if pool.status == "team_full" else "no_eligible_candidates"
    return JointResult(status, k, lam, (), cov, cov, cov, ())


def _effective_k(pool: _Pool, k: int) -> int:
    if k < 1:
        raise ValueError("k must be at least 1")
    return min(k, pool.open_positions, len(pool.eligible))


def _steps_for(pool: _Pool, chosen: Sequence[StudentProfile]) -> list[Pick]:
    reqs, team = pool.request.project.requirements, pool.request.team
    steps, so_far = [], []
    for i, c in enumerate(chosen):
        before = team_coverage(reqs, [*team, *so_far]).overall
        so_far.append(c)
        after = team_coverage(reqs, [*team, *so_far]).overall
        steps.append(Pick(c.user_id, i + 1, max(0.0, after - before), pool.quality[c.user_id]))
    return steps


def greedy_complete(request: RecommendationRequest, k: int, lam: float = 0.5,
                    weights: Mapping[str, float] = INITIAL_WEIGHTS) -> JointResult:
    """Greedy maximisation of F; ties broken by quality, then candidate id (deterministic)."""
    pool = _pool(request, weights)
    k_eff = _effective_k(pool, k)
    if k_eff == 0:
        return _empty(pool, k, lam)
    chosen: list[StudentProfile] = []
    remaining = sorted(pool.eligible, key=lambda c: c.user_id)  # max() keeps the first maximum: smallest id wins ties
    current = _objective(pool, chosen, k_eff, lam)
    for _ in range(k_eff):
        best = max(remaining, key=lambda c: (round(_objective(pool, [*chosen, c], k_eff, lam) - current, 12),
                                             pool.quality[c.user_id]))
        chosen.append(best)
        remaining.remove(best)
        current = _objective(pool, chosen, k_eff, lam)
    return _result(pool, chosen, k_eff, lam, _steps_for(pool, chosen))


def exact_complete(request: RecommendationRequest, k: int, lam: float = 0.5,
                   weights: Mapping[str, float] = INITIAL_WEIGHTS) -> JointResult:
    """Optimal set by enumeration (evaluation only). Raises if the search space is too large."""
    pool = _pool(request, weights)
    k_eff = _effective_k(pool, k)
    if k_eff == 0:
        return _empty(pool, k, lam)
    if comb(len(pool.eligible), k_eff) > MAX_EXACT_SETS:
        raise ValueError(f"too many sets to enumerate: C({len(pool.eligible)}, {k_eff})")
    best_set: tuple[StudentProfile, ...] = ()
    best_val = -1.0
    for combo in combinations(sorted(pool.eligible, key=lambda c: c.user_id), k_eff):
        val = _objective(pool, combo, k_eff, lam)
        if val > best_val + 1e-12:
            best_set, best_val = combo, val
    return _result(pool, best_set, k_eff, lam, _steps_for(pool, best_set))


def independent_top_k(request: RecommendationRequest, k: int, lam: float = 0.5,
                      weights: Mapping[str, float] = INITIAL_WEIGHTS) -> JointResult:
    """The baseline: the first k candidates of the one-at-a-time ranking, scored with the same F."""
    pool = _pool(request, weights)
    k_eff = _effective_k(pool, k)
    if k_eff == 0:
        return _empty(pool, k, lam)
    by_id = {c.user_id: c for c in pool.eligible}
    chosen = [by_id[cid] for cid in pool.ranked_ids[:k_eff]]
    return _result(pool, chosen, k_eff, lam, _steps_for(pool, chosen))
