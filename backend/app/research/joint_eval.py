"""Offline evaluation of joint multi-slot completion (contribution C2).

For every scenario with at least k open positions, compares three ways of
choosing k new members:

* independent top-k - the first k of the one-at-a-time ranking (current behaviour);
* joint greedy      - domain/joint.py::greedy_complete;
* exact optimum     - brute force over all k-sets (small pools only).

Reported per k: team coverage reached, redundant picks (members whose coverage
is entirely duplicated by others in the set), and the empirical approximation
ratio greedy/optimum of the objective F, which theory bounds below by 1 - 1/e.
Label-free: no suitability judgments are involved.
"""

from __future__ import annotations

import math
import statistics
import time
from datetime import datetime, timezone
from math import comb
from typing import Any

from app.domain.joint import MAX_EXACT_SETS, exact_complete, greedy_complete, independent_top_k
from app.domain.models import RecommendationRequest

from .methods import eligible_pool
from .runner import Evaluator
from .scenario import Scenario
from .stats import bootstrap_ci, paired_wilcoxon

BOUND = 1 - 1 / math.e


def run_joint_eval(scenarios: list[Scenario], ev: Evaluator, ks: tuple[int, ...] = (2, 3), lam: float = 0.5) -> dict:
    per_k: dict[int, dict[str, Any]] = {}
    for k in ks:
        rows: dict[str, dict[str, Any]] = {}
        for s in scenarios:
            pool, _ = eligible_pool(s)
            open_positions = s.project.target_size - len(s.team)
            if open_positions < k or len(pool) < k:
                continue
            req = RecommendationRequest(s.project, s.team, tuple(pool), ev.semantic(s, pool), s.committed_elsewhere)
            t0 = time.perf_counter()
            g = greedy_complete(req, k, lam)
            greedy_ms = (time.perf_counter() - t0) * 1000
            top = independent_top_k(req, k, lam)
            row = {"greedy_coverage": g.coverage_after, "topk_coverage": top.coverage_after,
                   "coverage_before": g.coverage_before,
                   "greedy_redundant": len(g.redundant), "topk_redundant": len(top.redundant),
                   "greedy_objective": g.objective, "topk_objective": top.objective, "greedy_ms": greedy_ms,
                   "exact_objective": None, "exact_coverage": None, "ratio": None}
            if comb(len(pool), k) <= MAX_EXACT_SETS:
                opt = exact_complete(req, k, lam)
                row.update(exact_objective=opt.objective, exact_coverage=opt.coverage_after,
                           ratio=(g.objective / opt.objective) if opt.objective > 0 else 1.0)
            rows[s.scenario_id] = row
        ids = sorted(rows)
        col = lambda key: [rows[i][key] for i in ids if rows[i][key] is not None]  # noqa: E731
        ratios = col("ratio")
        per_k[k] = {
            "scenarios": len(ids),
            "coverage": {"independent_top_k": bootstrap_ci(col("topk_coverage")),
                         "joint_greedy": bootstrap_ci(col("greedy_coverage")),
                         "exact_optimum": bootstrap_ci(col("exact_coverage"))},
            "added_coverage_gain_vs_topk": bootstrap_ci([rows[i]["greedy_coverage"] - rows[i]["topk_coverage"] for i in ids]),
            "paired_test_coverage": paired_wilcoxon(col("topk_coverage"), col("greedy_coverage")) if ids else None,
            "redundant_sets": {"independent_top_k": sum(1 for i in ids if rows[i]["topk_redundant"] > 0),
                               "joint_greedy": sum(1 for i in ids if rows[i]["greedy_redundant"] > 0)},
            "redundant_picks_mean": {"independent_top_k": bootstrap_ci(col("topk_redundant")),
                                     "joint_greedy": bootstrap_ci(col("greedy_redundant"))},
            "approximation_ratio": {"min": min(ratios) if ratios else None,
                                    "mean": statistics.mean(ratios) if ratios else None,
                                    "share_optimal": (sum(1 for r in ratios if r >= 1 - 1e-9) / len(ratios)) if ratios else None,
                                    "n": len(ratios), "theoretical_bound": BOUND},
            "median_greedy_ms": statistics.median(col("greedy_ms")) if ids else None,
            "per_scenario": rows,
        }
    return {"created_at": datetime.now(timezone.utc).isoformat(), "kind": "joint completion evaluation",
            "lam": lam, "encoder": ev.encoder.model_id, "scenarios_total": len(scenarios), "results": per_k,
            "note": "Label-free. Objective F = Coverage(T u S) + (lam/k) * sum of non-coverage quality; "
                    "greedy is guaranteed >= (1 - 1/e) of the optimum for this objective."}


def _f(x, d=3):
    return "--" if x is None else f"{x:.{d}f}"


def _ci(c: dict, d=3) -> str:
    if c.get("mean") is None:
        return "--"
    return f"{_f(c['mean'], d)} {{\\scriptsize[{_f(c['low'], d)}, {_f(c['high'], d)}]}}"


def latex_table(res: dict) -> str:
    rows = []
    for k, r in res["results"].items():
        cov, ar, red = r["coverage"], r["approximation_ratio"], r["redundant_sets"]
        p = r["paired_test_coverage"] or {}
        pv = p.get("p_value")
        rows.append(f"{k} & {r['scenarios']} & {_ci(cov['independent_top_k'])} & {_ci(cov['joint_greedy'])} & "
                    f"{_ci(cov['exact_optimum'])} & {red['independent_top_k']} / {red['joint_greedy']} & "
                    f"{_f(ar['min'])} & {_f(ar['share_optimal'] * 100 if ar['share_optimal'] is not None else None, 0)}\\% & "
                    f"{'$<$0.001' if pv is not None and pv < 0.001 else _f(pv)}" + r" \\")
    return "\n".join([
        r"\begin{table}[t]", r"\centering",
        r"\caption{Filling $k$ open positions on synthetic scenarios: team coverage reached (mean, 95\% bootstrap CI) "
        r"by the independent top-$k$ of the ranking, joint greedy selection and the exact optimum; sets containing a "
        r"redundant pick; and the worst greedy/optimum ratio of the objective (theoretical bound $1-1/e \approx 0.632$). "
        r"$p$: Wilcoxon signed-rank, joint vs independent coverage.}",
        r"\label{tab:joint}", r"\small",
        r"\begin{tabular}{ccccccccc}", r"\hline",
        r"$k$ & $n$ & Independent top-$k$ & Joint greedy & Exact optimum & Redundant sets & Worst ratio & Optimal & $p$ \\",
        r"\hline", *rows, r"\hline", r"\end{tabular}", r"\end{table}",
    ]) + "\n"


def figure(res: dict, path_base: str) -> list[str]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ks = list(res["results"])
    methods = [("independent_top_k", "Independent top-k", "#eb6834"), ("joint_greedy", "Joint greedy", "#2a78d6"),
               ("exact_optimum", "Exact optimum", "#1baf7a")]
    ink, muted, grid = "#0b0b0b", "#52514e", "#e4e3df"
    plt.rcParams.update({"font.family": "DejaVu Serif", "font.size": 8.5})
    fig, ax = plt.subplots(figsize=(4.6, 2.6), constrained_layout=True)
    width = 0.26
    for j, (key, label, color) in enumerate(methods):
        cis = [res["results"][k]["coverage"][key] for k in ks]
        xs = [i + (j - 1) * width for i in range(len(ks))]
        means = [c["mean"] for c in cis]
        err = [[c["mean"] - c["low"] for c in cis], [c["high"] - c["mean"] for c in cis]]
        ax.bar(xs, means, width=width * 0.92, color=color, edgecolor="white", linewidth=1.2, label=label, zorder=3)
        ax.errorbar(xs, means, yerr=err, fmt="none", ecolor=ink, elinewidth=0.9, capsize=2, zorder=4)
        for x, m in zip(xs, means):
            ax.annotate(f"{m:.2f}", (x, m), xytext=(0, 5), textcoords="offset points", ha="center", fontsize=7, color=ink)
    ax.set_xticks(range(len(ks)), [f"k = {k}" for k in ks])
    ax.set_ylim(0, 1.12)
    ax.set_ylabel("Team coverage reached", color=muted)
    ax.grid(axis="y", color=grid, linewidth=0.6, zorder=0)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.tick_params(colors=muted, length=0)
    ax.legend(frameon=False, fontsize=7.5, ncol=3, loc="upper center", bbox_to_anchor=(0.5, -0.12))
    out = []
    for ext in ("pdf", "png"):
        p = f"{path_base}.{ext}"
        fig.savefig(p, dpi=300, bbox_inches="tight")
        out.append(p)
    plt.close(fig)
    return out
