import itertools
import random

import pytest

from app.domain.market import (Market, balanced_assignment, demand, gini, independent_topk, metrics,
                               price_of_balance, welfare)


def _random_market(rng: random.Random, teams=3, cands=5, q=1, per_slot=1) -> Market:
    ts = {f"p{i}": rng.randint(1, 2) for i in range(teams)}
    scores = {(p, f"c{j}"): round(rng.random(), 3) for p in ts for j in range(cands) if rng.random() < 0.8}
    return Market(teams=ts, scores=scores, capacity=q, per_slot=per_slot)


def _brute(m: Market) -> tuple[int, float]:
    """Best (cardinality, weight) over all feasible b-matchings."""
    pairs = sorted(m.scores)
    best = (0, 0.0)
    for r in range(len(pairs), 0, -1):
        if r < best[0]:
            break
        for sub in itertools.combinations(pairs, r):
            per_team, per_cand = {}, {}
            ok = True
            for p, c in sub:
                per_team[p] = per_team.get(p, 0) + 1
                per_cand[c] = per_cand.get(c, 0) + 1
                if per_team[p] > m.quota(p) or per_cand[c] > m.cap(c):
                    ok = False
                    break
            if ok:
                w = sum(m.scores[x] for x in sub)
                best = max(best, (r, round(w, 6)))
    return best


@pytest.mark.parametrize("seed", range(25))
def test_min_cost_flow_is_the_optimal_b_matching(seed):
    m = _random_market(random.Random(seed))
    a = balanced_assignment(m)
    n = sum(len(cs) for cs in a.featured.values())
    assert (n, round(welfare(m, a), 6)) == _brute(m)
    assert all(len(cs) <= m.quota(p) for p, cs in a.featured.items())
    assert all(v <= m.cap(c) for c, v in a.load.items())


def test_ample_capacity_reproduces_independent_lists():
    m = _random_market(random.Random(3), teams=4, cands=8, q=10, per_slot=2)
    assert balanced_assignment(m).featured == independent_topk(m).featured


def test_star_candidate_is_spread_and_reach_grows():
    # every team's top choice is "star"; the independent lists feature her four times
    teams = {f"p{i}": 1 for i in range(4)}
    scores = {(p, "star"): 0.9 for p in teams}
    scores |= {(p, f"c{i}{j}"): 0.5 - 0.1 * j for i, p in enumerate(teams) for j in range(2)}
    m = Market(teams=teams, scores=scores, capacity=1, per_slot=1)
    ind, bal = independent_topk(m), balanced_assignment(m)
    assert ind.load["star"] == 4 and bal.load["star"] == 1
    mi, mb = metrics(m, ind), metrics(m, bal)
    assert mb["pool_reach"] > mi["pool_reach"] and mb["exposure_gini"] < mi["exposure_gini"]
    assert mb["max_load"] == 1
    assert 0 < price_of_balance(m, bal, ind) < 0.5
    assert demand(m, top=1)["star"] == 4


def test_deterministic_and_ordered_by_score():
    m = _random_market(random.Random(9), teams=5, cands=7, q=2, per_slot=2)
    a, b = balanced_assignment(m), balanced_assignment(m)
    assert a.featured == b.featured
    for p, cs in a.featured.items():
        assert [m.scores[(p, c)] for c in cs] == sorted((m.scores[(p, c)] for c in cs), reverse=True)


def test_gini():
    assert gini([1, 1, 1, 1]) == pytest.approx(0)
    assert gini([0, 0, 0, 4]) == pytest.approx(0.75)
    assert gini([]) == 0


def test_full_team_features_nobody():
    m = Market(teams={"p": 0, "q": 1}, scores={("p", "a"): 0.9, ("q", "a"): 0.4}, capacity=1, per_slot=3)
    a = balanced_assignment(m)
    assert a.featured == {"p": [], "q": ["a"]}
