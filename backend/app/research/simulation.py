"""Label-free simulation study (for the paper's demo / work-in-progress version).

Reports only quantities that do NOT depend on suitability judgments, so they are
not circular when computed on synthetic data:

* added skill coverage@5 - mean G(c, T) over each method's top five;
* soft-constraint violations@5 - share of the top five with a soft conflict;
* mandatory violations - must be 0 for every method (same filtered pool);
* median ranking time per method;
* behavioural checks - changed membership (Kendall tau), already-covered teams,
  alias invariance.

Assembl variants use the paper's INITIAL weights (renormalised for ablations);
nothing is calibrated, because the only labels available are simulated.
NDCG@5 / Precision@5 are deliberately absent: they need human judgments.
"""

from __future__ import annotations

import platform
import statistics
import time
from datetime import datetime, timezone
from typing import Any

from app.domain.engine import rank_candidates
from app.domain.features import team_slots
from app.domain.models import RecommendationRequest
from app.domain.scoring import FEATURES, INITIAL_WEIGHTS, NoActiveFeatures

from . import robustness
from .methods import M4_WEIGHTS, METHOD_NAMES, eligible_pool, m1_scores, m2_scores
from .metrics import added_coverage_at_k, violations_at_k
from .runner import Evaluator
from .stats import bootstrap_ci, paired_wilcoxon
from .scenario import Scenario

K = 5


def _ablation_weights(drop: str) -> dict[str, float]:
    kept = {f: INITIAL_WEIGHTS[f] for f in FEATURES if f != drop}
    total = sum(kept.values())
    return {f: w / total for f, w in kept.items()}


VARIANTS: dict[str, dict[str, float] | None] = {
    "M1": None, "M2": None, "M3": None,
    "M4": dict(M4_WEIGHTS),
    "M5": dict(INITIAL_WEIGHTS),
    **{f"M5 without {f}": _ablation_weights(f) for f in FEATURES},
}


def _sorted(scores: dict[str, float]) -> list[str]:
    return [c for c, _ in sorted(scores.items(), key=lambda kv: (-round(kv[1], 12), kv[0]))]


def _rank(variant: str, s: Scenario, pool, sem: dict[str, float]) -> list[str]:
    """Rank with timing-faithful code paths: Assembl variants run the full engine
    (eligibility, features, scoring, explanations); baselines run their scorer."""
    if variant == "M1":
        return _sorted(m1_scores(s.project, pool))
    if variant == "M2":
        return _sorted(m2_scores(s.project, pool))
    if variant == "M3":
        return _sorted({c.user_id: sem[c.user_id] for c in pool})
    try:
        res = rank_candidates(RecommendationRequest(s.project, s.team, tuple(pool), sem, s.committed_elsewhere),
                              VARIANTS[variant], require_unit_sum=False)
    except NoActiveFeatures:  # every remaining feature is undefined for this request
        return []
    return [r.candidate_id for r in res.ranked]


def run_simulation(scenarios: list[Scenario], ev: Evaluator, repeats: int = 3) -> dict[str, Any]:
    per: dict[str, dict[str, Any]] = {v: {"coverage": {}, "violations": {}, "mandatory": [], "ms": [], "kinds": {}}
                                      for v in VARIANTS}
    cold_ms: list[float] = []
    for s in scenarios:
        pool, _ = eligible_pool(s)
        t0 = time.perf_counter()
        fresh = Evaluator(ev.encoder, ev.registry)
        fresh.semantic(s, pool)
        cold_ms.append((time.perf_counter() - t0) * 1000)
        sem = ev.semantic(s, pool)
        by_id = {c.user_id: c for c in pool}
        slots = team_slots(s.project, s.team)
        for v in VARIANTS:
            times = []
            ranking: list[str] = []
            for _ in range(repeats):
                t = time.perf_counter()
                ranking = _rank(v, s, pool, sem)
                times.append((time.perf_counter() - t) * 1000)
            per[v]["ms"].append(statistics.median(times))
            cov = added_coverage_at_k(ranking, s.project, s.team, by_id, K)
            if cov is not None:
                per[v]["coverage"][s.scenario_id] = cov
            viol = violations_at_k(ranking, s.project, s.team, slots, by_id, s.committed_elsewhere, K)
            if viol["soft_violation_rate"] is not None:
                per[v]["violations"][s.scenario_id] = viol["soft_violation_rate"]
            per[v]["mandatory"].append(viol["mandatory_violations"])
            for kind, n in viol["soft_violation_kinds"].items():
                per[v]["kinds"][kind] = per[v]["kinds"].get(kind, 0) + n

    results = {
        v: {
            "added_coverage@5": bootstrap_ci(list(d["coverage"].values()))["mean"],
            "added_coverage@5_ci": bootstrap_ci(list(d["coverage"].values())),
            "n_coverage": len(d["coverage"]),
            "soft_violations@5": bootstrap_ci(list(d["violations"].values()))["mean"],
            "soft_violations@5_ci": bootstrap_ci(list(d["violations"].values())),
            "n_violations": len(d["violations"]),
            "violation_kinds": d["kinds"],
            "mandatory_violations": sum(d["mandatory"]),
            "median_ms": statistics.median(d["ms"]) if d["ms"] else None,
        }
        for v, d in per.items()
    }
    w5 = dict(INITIAL_WEIGHTS)
    behaviour = {
        "changed_membership": robustness.changed_membership(scenarios, ev.semantic, w5),
        "already_covered": robustness.already_covered(scenarios, ev.semantic, w5),
        "inconsistent_labels": robustness.label_variants(scenarios, ev.registry, ev.semantic, w5),
    }
    tau_ci = {m: bootstrap_ci(list(v.values())) for m, v in behaviour["changed_membership"]["per_scenario_tau"].items()}
    tests = {
        "M3 vs M4: added coverage@5": _paired(per["M3"]["coverage"], per["M4"]["coverage"]),
        "M4 vs M5: added coverage@5": _paired(per["M4"]["coverage"], per["M5"]["coverage"]),
        "M4 vs M5: soft violations@5": _paired(per["M4"]["violations"], per["M5"]["violations"]),
    }
    return {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "kind": "label-free simulation study",
        "is_research_evidence_about_suitability": False,
        "note": "Synthetic scenarios. Only label-free quantities are reported; no suitability judgments are used. "
                "Assembl variants use the paper's initial weights (ablations renormalised), nothing calibrated.",
        "scenarios": len(scenarios),
        "single_member_teams": sum(1 for s in scenarios if len(s.team) == 1),
        "multi_member_teams": sum(1 for s in scenarios if len(s.team) > 1),
        "mean_pool": statistics.mean(len(eligible_pool(s)[0]) for s in scenarios),
        "encoder": ev.encoder.model_id,
        "hardware": f"{platform.processor() or platform.machine()} / {platform.system()} {platform.release()} / "
                    f"Python {platform.python_version()}",
        "median_cold_encode_ms": statistics.median(cold_ms) if cold_ms else None,
        "weights": {v: w for v, w in VARIANTS.items() if w is not None},
        "method_names": METHOD_NAMES,
        "results": results,
        "tau_ci": tau_ci,
        "paired_tests": tests,
        "per_scenario": {v: {"added_coverage@5": d["coverage"], "soft_violations@5": d["violations"]}
                         for v, d in per.items()},
        "behaviour": behaviour,
        "statistics_note": "95% CIs: percentile bootstrap over scenarios (10,000 resamples, seed 2026). Paired tests: "
                           "Wilcoxon signed-rank (two-sided, zero differences dropped) on per-scenario values, "
                           "with the matched-pairs rank-biserial correlation and a bootstrap CI of the mean difference.",
    }


def _paired(a: dict[str, float], b: dict[str, float]) -> dict[str, Any]:
    """Paired comparison b - a over scenarios present in both."""
    common = sorted(set(a) & set(b))
    x, y = [a[k] for k in common], [b[k] for k in common]
    out = paired_wilcoxon(x, y)
    out["mean_difference_ci"] = bootstrap_ci([j - i for i, j in zip(x, y)])
    out["direction"] = "b - a"
    return out


# ---------------------------------------------------------------------------
# Output: LaTeX tables and Figure 3
# ---------------------------------------------------------------------------

def _f(x: float | None, pct: bool = False, digits: int = 3) -> str:
    if x is None:
        return "--"
    return f"{x * 100:.1f}" if pct else f"{x:.{digits}f}"


def _ci(c: dict, pct: bool = False, digits: int = 3) -> str:
    """'mean [low, high]' for a LaTeX cell."""
    if c.get("mean") is None:
        return "--"
    return f"{_f(c['mean'], pct, digits)} {{\\scriptsize[{_f(c['low'], pct, digits)}, {_f(c['high'], pct, digits)}]}}"


def _p(p: float | None) -> str:
    if p is None:
        return "--"
    return "$<$0.001" if p < 0.001 else f"{p:.3f}"


NL = "\n"
EOL = " \\\\"  # LaTeX row end


def latex_tables(sim: dict[str, Any]) -> str:
    r = sim["results"]
    tci = sim["tau_ci"]
    names = {"M1": "M1 Skill overlap", "M2": "M2 TF-IDF", "M3": "M3 Semantic only", "M4": "M4 Semantic + skill gap",
             "M5": "M5 Full Assembl"}
    rows = []
    for m in ["M1", "M2", "M3", "M4", "M5"]:
        x = r[m]
        rows.append(f"{names[m]} & {_ci(x['added_coverage@5_ci'])} & {_ci(x['soft_violations@5_ci'], pct=True)} & "
                    f"{x['mandatory_violations']} & {_ci(tci[m], digits=2)} & {_f(x['median_ms'], digits=2)}" + EOL)
    n_cov = r["M1"]["n_coverage"]
    t2 = NL.join([
        r"\begin{table}[t]", r"\centering",
        r"\caption{Label-free results on " + str(sim["scenarios"]) + r" synthetic scenarios (top five per method), "
        r"mean with 95\% bootstrap confidence interval over scenarios ($n=" + str(n_cov) + r"$; for $\tau$, $n="
        + str(tci["M1"]["n"]) + r"$). Kendall's $\tau$ compares rankings before and after a change in team membership; "
        r"1.00 means the ranking ignores the team. NDCG@5 and Precision@5 require human judgments and are not reported.}",
        r"\label{tab:simulation}", r"\small",
        r"\begin{tabular}{lccccc}", r"\hline",
        r"Method & Added skill & Soft constraint & Mandatory & Kendall's $\tau$ & Median ranking" + EOL,
        r" & coverage@5 & violations (\%) & violations & (changed team) & time (ms)" + EOL, r"\hline",
        *rows, r"\hline", r"\end{tabular}", r"\end{table}",
    ])
    arows = []
    for v in ["M5", *[f"M5 without {f}" for f in FEATURES]]:
        x = r[v]
        arows.append(f"{v} & {_ci(x['added_coverage@5_ci'])} & {_ci(x['soft_violations@5_ci'], pct=True)} & "
                     f"{x['mandatory_violations']}" + EOL)
    t3 = NL.join([
        r"\begin{table}[t]", r"\centering",
        r"\caption{Ablations on the same synthetic scenarios, mean with 95\% bootstrap confidence interval. Each variant "
        r"removes one feature and renormalises the paper's initial weights; no weights are calibrated.}",
        r"\label{tab:ablation}", r"\small",
        r"\begin{tabular}{lccc}", r"\hline",
        r"Variant & Added skill coverage@5 & Soft constraint violations (\%) & Mandatory violations" + EOL, r"\hline",
        *arows, r"\hline", r"\end{tabular}", r"\end{table}",
    ])
    trows = []
    for label, t in sim["paired_tests"].items():
        comparison, measure = (part.strip() for part in label.split(":"))
        pct = "violations" in measure
        trows.append(f"{comparison} & {measure} & {t['n']} & {_ci(t['mean_difference_ci'], pct=pct)} & "
                     f"{_f(t['rank_biserial'], digits=2)} & {_f(t['statistic'], digits=1)} & {_p(t['p_value'])}" + EOL)
    t4 = NL.join([
        r"\begin{table}[t]", r"\centering",
        r"\caption{Paired comparisons over scenarios (difference = second method $-$ first). Wilcoxon signed-rank test "
        r"(two-sided, zero differences dropped); $r$ is the matched-pairs rank-biserial correlation; the mean difference "
        r"is shown with its 95\% bootstrap confidence interval (violations in percentage points).}",
        r"\label{tab:paired}", r"\small",
        r"\begin{tabular}{llccccc}", r"\hline",
        r"Comparison & Measure & $n$ & Mean difference & $r$ & $W$ & $p$" + EOL, r"\hline",
        *trows, r"\hline", r"\end{tabular}", r"\end{table}",
    ])
    return t2 + NL + NL + t3 + NL + NL + t4 + NL


def figure3(sim: dict[str, Any], path_base: str) -> list[str]:
    """Three small multiples (one measure per panel, shared method order):
    (a) added coverage@5, (b) soft violations@5, (c) Kendall's tau after a team change,
    each with 95% bootstrap CI whiskers. Team-aware methods vs team-blind baselines."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch

    methods = ["M1", "M2", "M3", "M4", "M5"]
    r = sim["results"]
    tci = sim["tau_ci"]

    def series(cis: list[dict], scale: float = 1.0):
        means = [c["mean"] * scale for c in cis]
        err = [[(c["mean"] - c["low"]) * scale for c in cis], [(c["high"] - c["mean"]) * scale for c in cis]]
        return means, err

    panels = [
        ("(a) Added skill coverage@5", *series([r[m]["added_coverage@5_ci"] for m in methods]), "{:.3f}", None),
        ("(b) Soft constraint violations@5 (%)", *series([r[m]["soft_violations@5_ci"] for m in methods], 100),
         "{:.1f}", None),
        (r"(c) Kendall's $\tau$ after a team change", *series([tci[m] for m in methods]), "{:.2f}", (0, 1.18)),
    ]
    team_aware, baseline = "#2a78d6", "#eb6834"   # categorical slots 1 and 2 (validated: all checks pass)
    ink, muted, grid = "#0b0b0b", "#52514e", "#e4e3df"
    plt.rcParams.update({"font.family": "DejaVu Serif", "font.size": 8.5})
    fig, axes = plt.subplots(1, 3, figsize=(7.2, 2.5), constrained_layout=True)
    for ax, (title, vals, err, fmt, ylim) in zip(axes, panels):
        colors = [team_aware if m in ("M4", "M5") else baseline for m in methods]
        bars = ax.bar(methods, vals, width=0.62, color=colors, edgecolor="white", linewidth=1.5, zorder=3)
        ax.errorbar(range(len(methods)), vals, yerr=err, fmt="none", ecolor=ink, elinewidth=0.9, capsize=2.5, zorder=4)
        for i, (b, v) in enumerate(zip(bars, vals)):
            ax.annotate(fmt.format(v), (b.get_x() + b.get_width() / 2, v + err[1][i]), xytext=(0, 2),
                        textcoords="offset points", ha="center", va="bottom", fontsize=7.5, color=ink)
        ax.set_title(title, fontsize=8.5, color=ink, loc="left")
        top = max(v + e for v, e in zip(vals, err[1])) * 1.2 if ylim is None else ylim[1]
        ax.set_ylim(0, top)
        ax.grid(axis="y", color=grid, linewidth=0.6, zorder=0)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color(muted)
        ax.tick_params(colors=muted, length=0)
    fig.legend(handles=[Patch(color=baseline, label="Ignores the team (M1–M3)"),
                        Patch(color=team_aware, label="Team-aware (M4, M5)")],
               loc="lower center", ncol=2, frameon=False, bbox_to_anchor=(0.5, -0.12), fontsize=8)
    out = []
    for ext in ("pdf", "png"):
        p = f"{path_base}.{ext}"
        fig.savefig(p, dpi=300, bbox_inches="tight")
        out.append(p)
    plt.close(fig)
    return out
