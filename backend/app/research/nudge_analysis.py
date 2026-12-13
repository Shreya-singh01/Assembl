"""Analysis of the explainable-nudge field experiment (contribution C1).

Unit of analysis: the project (arms are assigned per project). For every
project that sent at least one invitation from the recommendation list:

* gap_selectivity  = mean G of invited candidates - mean G of candidates shown
                     (positive: the team picked candidates who fill more of its gaps
                     than the list average);
* similarity_selectivity = mean similarity-to-team of invited - of shown
                     (negative: the team picked less similar people than average);
* acceptance_rate  = accepted / answered invitations;
* new_tie_rate     = share of invitees with no prior collaboration path to the
                     team in the co-membership network (distance >= 3 or none);
* new_tie_selectivity = new_tie_rate of invitees - the same share among shown.

H1: gap_selectivity is higher, and similarity_selectivity lower, in the
    `explained` arm than in `ranked_only`.
H1b: new_tie_selectivity is higher in `explained` (explanations of *which gap* a
     candidate fills lead teams beyond familiar collaborators).
H2: acceptance_rate is not lower in `explained`.

Tests: two-sided Mann-Whitney U between arms, with a bootstrap CI of the
difference in means (resampling projects within each arm).
`simulate_logs` produces clearly labelled synthetic logs to dry-run the pipeline.
"""

from __future__ import annotations

import random
from collections import defaultdict
from statistics import mean
from typing import Any, Iterable

import numpy as np
from scipy import stats as sps

ARMS = ("explained", "ranked_only")
METRICS = ("gap_selectivity", "similarity_selectivity", "new_tie_rate", "new_tie_selectivity", "acceptance_rate",
           "invites")
NEW_TIE_MIN_DIST = 3


def _is_new_tie(row: dict) -> float | None:
    if "net_dist" not in row:
        return None                       # logged before the network measure existed
    d = row["net_dist"]
    return 1.0 if d is None or d >= NEW_TIE_MIN_DIST else 0.0


def project_metrics(impressions: Iterable[dict], invitations: Iterable[dict]) -> dict[str, dict[str, Any]]:
    shown: dict[str, dict[str, dict]] = defaultdict(dict)
    arm_of: dict[str, str] = {}
    for imp in impressions:
        pid = str(imp["project_id"])
        shown[pid][str(imp["candidate_id"])] = imp  # latest wins if logged more than once
        arm_of[pid] = imp["arm"]
    out: dict[str, dict[str, Any]] = {}
    invited: dict[str, list[dict]] = defaultdict(list)
    for inv in invitations:
        ctx = inv.get("context")
        if inv.get("kind") == "invite" and ctx:
            invited[str(inv["project_id"])].append(inv)
    for pid, invs in invited.items():
        pool = list(shown.get(pid, {}).values())
        if not pool:
            continue

        def avg(rows: list[dict], key: str) -> float | None:
            vals = [r[key] for r in rows if r.get(key) is not None]
            return mean(vals) if vals else None

        inv_ctx = [i["context"] for i in invs]
        g_inv, g_all = avg(inv_ctx, "added_coverage"), avg(pool, "added_coverage")
        s_inv, s_all = avg(inv_ctx, "sim_to_team"), avg(pool, "sim_to_team")
        nt_inv = [x for x in map(_is_new_tie, inv_ctx) if x is not None]
        nt_all = [x for x in map(_is_new_tie, pool) if x is not None]
        new_tie_rate = mean(nt_inv) if nt_inv else None
        # The student said yes once the invitation is accepted, whatever the team decided afterwards.
        said_yes = ("accepted", "joined", "not_selected")
        answered = [i for i in invs if i.get("status") in (*said_yes, "declined")]
        out[pid] = {
            "arm": inv_ctx[0].get("arm") or arm_of.get(pid),
            "invites": len(invs),
            "gap_selectivity": None if g_inv is None or g_all is None else g_inv - g_all,
            "similarity_selectivity": None if s_inv is None or s_all is None else s_inv - s_all,
            "new_tie_rate": new_tie_rate,
            "new_tie_selectivity": None if new_tie_rate is None or not nt_all else new_tie_rate - mean(nt_all),
            "acceptance_rate": (sum(1 for i in answered if i["status"] in said_yes) / len(answered)) if answered else None,
        }
    return out


def _diff_ci(a: list[float], b: list[float], n: int = 10_000, seed: int = 2026) -> dict[str, float | None]:
    if not a or not b:
        return {"diff": None, "low": None, "high": None}
    rng = np.random.default_rng(seed)
    xa, xb = np.asarray(a), np.asarray(b)
    diffs = xa[rng.integers(0, len(xa), (n, len(xa)))].mean(1) - xb[rng.integers(0, len(xb), (n, len(xb)))].mean(1)
    return {"diff": float(xa.mean() - xb.mean()), "low": float(np.quantile(diffs, 0.025)),
            "high": float(np.quantile(diffs, 0.975))}


def analyze(impressions: Iterable[dict], invitations: Iterable[dict]) -> dict[str, Any]:
    per = project_metrics(impressions, invitations)
    report: dict[str, Any] = {"projects": len(per),
                              "projects_per_arm": {a: sum(1 for p in per.values() if p["arm"] == a) for a in ARMS},
                              "comparisons": {}}
    for m in METRICS:
        e = [p[m] for p in per.values() if p["arm"] == "explained" and p[m] is not None]
        c = [p[m] for p in per.values() if p["arm"] == "ranked_only" and p[m] is not None]
        test = None
        if len(e) >= 2 and len(c) >= 2:
            u = sps.mannwhitneyu(e, c, alternative="two-sided")
            test = {"U": float(u.statistic), "p_value": float(u.pvalue),
                    "rank_biserial": 1 - 2 * float(u.statistic) / (len(e) * len(c))}
        report["comparisons"][m] = {
            "explained_mean": mean(e) if e else None, "ranked_only_mean": mean(c) if c else None,
            "n_explained": len(e), "n_ranked_only": len(c),
            "difference_explained_minus_ranked_only": _diff_ci(e, c), "mann_whitney": test,
        }
    small = min(report["projects_per_arm"].values()) if per else 0
    report["warnings"] = ([f"Only {small} project(s) in the smaller arm; treat results as exploratory."]
                          if small < 15 else [])
    report["per_project"] = per
    return report


def simulate_logs(n_projects: int = 40, effect: float = 0.08, seed: int = 7) -> tuple[list[dict], list[dict]]:
    """SYNTHETIC impressions/invitations for dry-running the analysis. Never report these."""
    rng = random.Random(seed)
    impressions, invitations = [], []
    for p in range(n_projects):
        pid, arm = f"sim-project-{p}", ARMS[p % 2]
        cands = [{"candidate_id": f"{pid}-c{i}", "rank": i + 1, "added_coverage": max(0.0, rng.gauss(0.15, 0.1)),
                  "sim_to_team": rng.uniform(0.2, 0.8),
                  "net_dist": rng.choice([1, 1, 2, 2, 3, None, None])} for i in range(10)]
        for c in cands:
            impressions.append({**c, "project_id": pid, "arm": arm})
        # explained teams weight added coverage more when choosing whom to invite
        weight = 1.0 + (effect * 40 if arm == "explained" else 0.0)
        scored = sorted(cands, key=lambda c: -(weight * c["added_coverage"] - c["sim_to_team"] * 0.3
                                            + (0.15 if c["net_dist"] in (1, 2) and arm == "ranked_only" else 0)
                                            + rng.gauss(0, 0.2)))
        for c in scored[: rng.randint(1, 3)]:
            invitations.append({"project_id": pid, "kind": "invite", "context": {**c, "arm": arm},
                                "status": rng.choice(["accepted", "accepted", "declined", "pending"])})
    return impressions, invitations


async def load_from_db(db) -> tuple[list[dict], list[dict]]:
    imps = [i async for i in db.impressions.find({}, {"_id": 0})]
    invs = [i async for i in db.invitations.find({"kind": "invite", "context": {"$ne": None}}, {"_id": 0})]
    return imps, invs
