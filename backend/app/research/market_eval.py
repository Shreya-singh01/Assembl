"""Offline evaluation of congestion-aware recommendations (contribution C3). Label-free.

For each seed, a complete SYNTHETIC marketplace (300 students, 40 projects, the
same generator as the demo database) is built in an in-memory database, every
open team's candidates are ranked with the real engine, and two policies are
compared on the same scores:

* independent - every team features its own top L x open-slots (today);
* balanced    - the min-cost-flow b-matching (each candidate featured to <= q teams).

Static metrics: exposure Gini, pool reach, max load, price of balance.
Recruiting simulation: in every round each open team invites, for each open
slot, its next not-yet-invited candidate in the order it is shown (featured
first, then score order); a candidate receiving several offers accepts the one
with the highest score and declines the others. Measured: wasted (declined)
invitations, slots filled after rounds 1 and 3, and final mean team coverage.
Candidate preferences = team scores is a stated simplification; no human
labels are involved, so these are mechanism results, not user-study results.
"""

from __future__ import annotations

import time
from collections import defaultdict
from statistics import mean
from typing import Any

from app.domain.coverage import team_coverage
from app.domain.market import (Assignment, Market, balanced_assignment, independent_topk, metrics,
                               price_of_balance)

from .stats import bootstrap_ci, paired_wilcoxon

POLICIES = ("independent", "balanced")


async def synthetic_market(seed: int, encoder, students: int = 300, projects: int = 40):
    from mongomock_motor import AsyncMongoMockClient

    from app.db.mongo import ensure_indexes
    from app.services.embedding_store import EmbeddingStore
    from app.services.market import build_market
    from app.synthdata.platform import load

    db = AsyncMongoMockClient(tz_aware=True)[f"market_eval_{seed}"]
    await ensure_indexes(db, memory=True)
    await load(db, students=students, projects=projects, seed=seed, direct_chats=0, research=False)
    requests: dict = {}
    market = await build_market(db, EmbeddingStore(db, encoder), capacity=2, per_slot=3, requests=requests)
    return market, requests


def shown_order(market: Market, a: Assignment, team: str) -> list[str]:
    featured = a.featured.get(team, [])
    fs = set(featured)
    return featured + [c for c in market.ranked(team) if c not in fs]


def simulate_recruiting(market: Market, a: Assignment, requests: dict, rounds: int = 6) -> dict[str, Any]:
    open_slots = {p: n for p, n in market.teams.items() if n > 0}
    total = sum(open_slots.values())
    invited: dict[str, set[str]] = defaultdict(set)
    joined: dict[str, list[str]] = defaultdict(list)
    taken: set[str] = set()
    sent = declined = 0
    filled_by_round = []
    orders = {p: shown_order(market, a, p) for p in open_slots}
    for _ in range(rounds):
        offers: dict[str, list[str]] = defaultdict(list)
        for p in sorted(open_slots):
            if open_slots[p] <= 0:
                continue
            nxt = [c for c in orders[p] if c not in invited[p] and c not in taken][: open_slots[p]]
            for c in nxt:
                invited[p].add(c)
                offers[c].append(p)
        for c in sorted(offers):
            ps = offers[c]
            best = max(ps, key=lambda p: (market.scores[(p, c)], p))
            joined[best].append(c)
            open_slots[best] -= 1
            taken.add(c)
            sent += len(ps)
            declined += len(ps) - 1
        filled_by_round.append(sum(len(v) for v in joined.values()) / total if total else 1.0)
    coverages = []
    for p, req in requests.items():
        if market.teams.get(p, 0) <= 0:
            continue
        by_id = {c.user_id: c for c in req.candidates}
        team = [*req.team, *(by_id[c] for c in joined[p])]
        coverages.append(team_coverage(req.project.requirements, team).overall)
    return {"invitations": sent, "wasted_share": declined / sent if sent else 0.0,
            "filled_round1": filled_by_round[0], "filled_round3": filled_by_round[min(2, rounds - 1)],
            "filled_final": filled_by_round[-1], "filled_by_round": filled_by_round,
            "mean_coverage": mean(coverages) if coverages else None}


def evaluate_market(market: Market, requests: dict, q: int, per_slot: int) -> dict[str, Any]:
    m = Market(teams=market.teams, scores=market.scores, capacity=q, per_slot=per_slot)
    t0 = time.perf_counter()
    bal = balanced_assignment(m)
    solve_ms = (time.perf_counter() - t0) * 1000
    ind = independent_topk(m)
    out: dict[str, Any] = {"solve_ms": solve_ms, "price_of_balance": price_of_balance(m, bal, ind),
                           "teams": sum(1 for n in m.teams.values() if n > 0), "candidates": len(m.candidates)}
    for name, a in (("independent", ind), ("balanced", bal)):
        out[name] = {**metrics(m, a), **simulate_recruiting(m, a, requests),
                     "exposure": sorted(a.load.get(c, 0) for c in m.candidates)}
    return out


STATIC = ("exposure_gini", "pool_reach", "max_load")
DYNAMIC = ("wasted_share", "filled_round1", "filled_round3", "mean_coverage")


def summarize(per_seed: list[dict]) -> dict[str, Any]:
    out: dict[str, Any] = {"n_markets": len(per_seed)}
    for key in (*STATIC, *DYNAMIC):
        a = [r["independent"][key] for r in per_seed]
        b = [r["balanced"][key] for r in per_seed]
        out[key] = {"independent": bootstrap_ci(a), "balanced": bootstrap_ci(b),
                    "difference": bootstrap_ci([y - x for x, y in zip(a, b)]), "wilcoxon": paired_wilcoxon(a, b)}
    out["price_of_balance"] = bootstrap_ci([r["price_of_balance"] for r in per_seed])
    out["solve_ms_median"] = sorted(r["solve_ms"] for r in per_seed)[len(per_seed) // 2]
    out["filled_by_round"] = {p: [mean(r[p]["filled_by_round"][i] for r in per_seed)
                                  for i in range(len(per_seed[0][p]["filled_by_round"]))] for p in POLICIES}
    return out


async def run_market_eval(encoder, seeds: list[int], q: int = 2, per_slot: int = 3,
                          ablation: tuple[tuple[int, ...], tuple[int, ...]] = ((1, 2, 3), (2, 3, 5))) -> dict[str, Any]:
    markets = []
    for s in seeds:
        markets.append(await synthetic_market(s, encoder))
    main = [evaluate_market(m, r, q, per_slot) for m, r in markets]
    abl = {}
    for qq in ablation[0]:
        for ll in ablation[1]:
            rows = main if (qq, ll) == (q, per_slot) else [evaluate_market(m, r, qq, ll) for m, r in markets]
            abl[f"q={qq},L={ll}"] = {
                k: {p: mean(x[p][k] for x in rows) for p in POLICIES} for k in ("exposure_gini", "pool_reach", "wasted_share")
            } | {"price_of_balance": mean(x["price_of_balance"] for x in rows)}
    return {"notice": "SYNTHETIC marketplaces; label-free mechanism evaluation (not a user study).",
            "encoder": getattr(encoder, "model_id", str(encoder)), "seeds": seeds, "q": q, "per_slot": per_slot,
            "summary": summarize(main), "ablation": abl,
            "per_seed": [{k: v for k, v in r.items()} for r in main]}


# ---------------------------------------------------------------------------
# outputs
# ---------------------------------------------------------------------------

def _fmt(ci: dict, pct: bool = True) -> str:
    f = (lambda v: f"{100 * v:.1f}") if pct else (lambda v: f"{v:.2f}")
    return f"{f(ci['mean'])} [{f(ci['low'])}, {f(ci['high'])}]"


def latex_table(res: dict) -> str:
    s = res["summary"]
    rows = [("Exposure Gini $\\downarrow$", "exposure_gini", False), ("Pool reach (\\%) $\\uparrow$", "pool_reach", True),
            ("Max.\\ featured load $\\downarrow$", "max_load", False),
            ("Wasted invitations (\\%) $\\downarrow$", "wasted_share", True),
            ("Slots filled, round 1 (\\%) $\\uparrow$", "filled_round1", True),
            ("Slots filled, round 3 (\\%) $\\uparrow$", "filled_round3", True),
            ("Mean team coverage $\\uparrow$", "mean_coverage", False)]
    lines = ["\\begin{table}[t]", "\\centering", "\\small",
             f"\\caption{{Congestion-aware vs.\\ independent recommendation on {s['n_markets']} synthetic "
             f"marketplaces (300 students, 40 projects each; $q={res['q']}$, $L={res['per_slot']}$). "
             "Means with 95\\% bootstrap CIs; $p$: paired Wilcoxon over marketplaces. Label-free.}",
             "\\label{tab:market}", "\\begin{tabular}{lccc}", "\\toprule",
             "Metric & Independent & Balanced (min-cost flow) & $p$ \\\\", "\\midrule"]
    for label, key, pct in rows:
        w = s[key]["wilcoxon"]
        p = w.get("p_value")
        lines.append(f"{label} & {_fmt(s[key]['independent'], pct)} & {_fmt(s[key]['balanced'], pct)} & "
                     f"{'--' if p is None else f'{p:.3g}'} \\\\")
    pob = s["price_of_balance"]
    lines += ["\\midrule", f"Price of balance (\\%) & \\multicolumn{{2}}{{c}}{{{_fmt(pob)}}} & \\\\",
              "\\bottomrule", "\\end{tabular}", "\\end{table}", ""]
    return "\n".join(lines)


def figure(res: dict, path_base: str) -> list[str]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    colors = {"independent": "#eb6834", "balanced": "#2a78d6"}
    labels = {"independent": "Independent top-L", "balanced": "Balanced (min-cost flow)"}
    plt.rcParams.update({"font.family": "DejaVu Serif", "font.size": 8.5})
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(7.0, 2.7))
    first = res["per_seed"][0]
    for p in ("independent", "balanced"):
        x = np.asarray(first[p]["exposure"], dtype=float)
        cum = np.concatenate([[0], np.cumsum(x) / x.sum()]) if x.sum() else np.zeros(len(x) + 1)
        ax1.plot(np.linspace(0, 1, len(cum)), cum, color=colors[p], label=labels[p], lw=1.6)
        f = res["summary"]["filled_by_round"][p]
        ax2.plot(range(1, len(f) + 1), [100 * v for v in f], marker="o", ms=3, color=colors[p], label=labels[p], lw=1.6)
    ax1.plot([0, 1], [0, 1], color="#9a9893", lw=0.8, ls="--", label="Equal exposure")
    ax1.set_xlabel("Share of candidates (least to most featured)")
    ax1.set_ylabel("Share of featured slots")
    ax1.set_title("(a) Exposure Lorenz curve")
    ax2.set_xlabel("Invitation round")
    ax2.set_ylabel("Open slots filled (%)")
    ax2.set_title("(b) Recruiting simulation")
    for ax in (ax1, ax2):
        ax.grid(color="#e4e3df", lw=0.6)
        ax.spines[["top", "right"]].set_visible(False)
    ax1.legend(frameon=False, fontsize=7, loc="upper left")
    fig.tight_layout()
    out = []
    for ext in ("pdf", "png"):
        fig.savefig(f"{path_base}.{ext}", dpi=200)
        out.append(f"{path_base}.{ext}")
    plt.close(fig)
    return out
