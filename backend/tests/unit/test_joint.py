import itertools
import math
import random

import pytest

from app.domain.coverage import team_coverage
from app.domain.joint import exact_complete, greedy_complete, independent_top_k
from tests.factories import SCENARIO_A_REQS, person, req, request, scenario_a_project, scenario_a_team

SKILLS = ["React", "Machine Learning", "Node.js", "PostgreSQL", "Figma"]


def _random_people(rng: random.Random, n: int, prefix: str):
    out = []
    for i in range(n):
        skills = {s: rng.randint(1, 4) for s in rng.sample(SKILLS, rng.randint(0, 3))}
        out.append(person(f"{prefix}{i:02d}", skills, primary_roles=[rng.choice(["Backend", "Designer", "ML"])]))
    return out


def test_coverage_is_monotone_submodular():
    """f(A + x) - f(A) >= f(B + x) - f(B) for A subset of B (diminishing returns), and f is monotone."""
    rng = random.Random(1)
    reqs = (req("React", 2, 3), req("Node.js", 3, 3), req("PostgreSQL", 3, 2), req("Figma", 1, 2))
    for _ in range(300):
        people = _random_people(rng, 6, "p")
        a = people[: rng.randint(0, 2)]
        b = a + people[len(a): len(a) + rng.randint(0, 3)]
        x = people[-1]
        f = lambda s: team_coverage(reqs, s).overall if s else 0.0  # noqa: E731
        assert f(b) >= f(a) - 1e-12
        assert f(a + [x]) - f(a) >= f(b + [x]) - f(b) - 1e-12


def test_greedy_within_one_minus_one_over_e_of_optimum():
    rng = random.Random(7)
    project = scenario_a_project(target_size=6, vacant_roles=("Backend", "Designer"))
    worst = 1.0
    for trial in range(40):
        cands = _random_people(rng, 10, f"c{trial}_")
        r = request(project, scenario_a_team(), cands, {c.user_id: rng.random() for c in cands})
        for k in (2, 3):
            g, opt = greedy_complete(r, k), exact_complete(r, k)
            assert g.objective <= opt.objective + 1e-9
            assert g.objective >= (1 - 1 / math.e) * opt.objective - 1e-9
            worst = min(worst, g.objective / opt.objective)
    assert worst > 0.9  # in practice greedy is far better than the worst-case bound


def test_joint_avoids_duplicate_gap_fillers():
    """Independent top-2 picks two backend developers who fill the same gap; joint picks complementary people."""
    project = scenario_a_project(target_size=4)
    # be1 and be2 both cover only Node.js and look most relevant; pg covers only PostgreSQL.
    be1 = person("be1", {"Node.js": 3}, primary_roles=["Backend"])
    be2 = person("be2", {"Node.js": 3}, primary_roles=["Backend"])
    pg = person("pg", {"PostgreSQL": 2}, primary_roles=["Designer"])
    sem = {"be1": 0.9, "be2": 0.9, "pg": 0.2}
    r = request(project, scenario_a_team(), [be1, be2, pg], sem)
    top = independent_top_k(r, 2)
    joint = greedy_complete(r, 2)
    assert set(top.candidate_ids) == {"be1", "be2"}
    assert set(top.redundant) == {"be1", "be2"}
    assert joint.redundant == ()
    assert joint.coverage_after >= top.coverage_after
    assert joint.coverage_after == pytest.approx(1.0)


def test_k_capped_by_open_positions_and_pool_and_deterministic():
    project = scenario_a_project(target_size=3)  # team of 2 -> one open position
    cands = [person(f"x{i}", {"Node.js": 2}) for i in range(4)]
    r = request(project, scenario_a_team(), cands)
    res = greedy_complete(r, 3)
    assert res.k == 1 and len(res.picks) == 1
    assert res.candidate_ids == greedy_complete(r, 3).candidate_ids == ["x0"]  # ties -> smallest id


def test_full_team_returns_empty():
    project = scenario_a_project(target_size=2)
    res = greedy_complete(request(project, scenario_a_team(), [person("x", {"Node.js": 3})]), 2)
    assert res.status == "team_full" and res.picks == ()


def test_k_must_be_positive():
    with pytest.raises(ValueError):
        greedy_complete(request(scenario_a_project(), scenario_a_team(), [person("x")]), 0)


def test_objective_matches_definition():
    project = scenario_a_project(target_size=5)
    cands = [person("a", {"Node.js": 3}), person("b", {"PostgreSQL": 2}), person("c", {"React": 4})]
    r = request(project, scenario_a_team(), cands, {"a": 0.5, "b": 0.5, "c": 0.5})
    res = greedy_complete(r, 2, lam=0.0)
    assert res.objective == pytest.approx(res.coverage_after)
    assert sum(p.added_coverage for p in res.picks) == pytest.approx(res.coverage_after - res.coverage_before)
    # with lam = 0 the greedy optimum is the best pair by coverage
    best = max(itertools.combinations(cands, 2),
               key=lambda s: team_coverage(SCENARIO_A_REQS, [*scenario_a_team(), *s]).overall)
    assert set(res.candidate_ids) == {c.user_id for c in best}
