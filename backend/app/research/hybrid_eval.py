"""Checks for HYBRID scenarios (real participants mixed with synthetic profiles).

* `real_only(scenarios)` - the same scenarios restricted to real candidates, so
  every result can also be reported for real students alone.
* `origin_check(scenarios, ev)` - are real candidates ranked fairly next to
  synthetic ones? Real profiles are usually sparser (fewer skills, blank
  fields), so the M5 ranking could push them down for reasons unrelated to
  fit. Per scenario we compare the share of real candidates in the M5 top-5
  with their share of the eligible pool (paired Wilcoxon over scenarios).
  A clearly negative difference means sparse real profiles are disadvantaged.
"""

from __future__ import annotations

from typing import Any

from .methods import eligible_pool, run_methods
from .runner import Evaluator
from .scenario import Scenario
from .stats import bootstrap_ci, paired_wilcoxon

K = 5


def has_hybrid(scenarios: list[Scenario]) -> bool:
    return any(s.provenance == "hybrid" for s in scenarios)


def real_only(scenarios: list[Scenario]) -> list[Scenario]:
    return [r for s in scenarios if (r := s.real_only()) is not None]


def origin_check(scenarios: list[Scenario], ev: Evaluator) -> dict[str, Any]:
    pool_share, top_share, rows = [], [], {}
    for s in scenarios:
        if s.provenance != "hybrid":
            continue
        pool, _ = eligible_pool(s)
        real = {c.user_id for c in pool} & s.real_candidate_ids
        if not real or len(real) == len(pool) or len(pool) < K:
            continue                         # nothing to compare in this scenario
        top = run_methods(s, pool, ev.semantic(s, pool))["M5"][:K]
        ps, ts = len(real) / len(pool), sum(1 for c in top if c in real) / K
        pool_share.append(ps)
        top_share.append(ts)
        rows[s.scenario_id] = {"real_in_pool": len(real), "pool": len(pool), "pool_share": ps, "top5_share": ts}
    return {
        "scenarios": len(rows),
        "pool_share": bootstrap_ci(pool_share),
        "top5_share": bootstrap_ci(top_share),
        "difference_top5_minus_pool": bootstrap_ci([t - p for p, t in zip(pool_share, top_share)]),
        "wilcoxon": paired_wilcoxon(pool_share, top_share) if len(rows) >= 2 else None,
        "interpretation": "difference < 0: real candidates appear in the top-5 less often than their share of the "
                          "pool (sparser real profiles may be disadvantaged); > 0: more often.",
        "per_scenario": rows,
    }
