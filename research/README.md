# Research workspace

| Path | Contents |
|---|---|
| `scenarios/synthetic/` | 60 **synthetic** scenarios with **simulated** ratings (12 base projects × 5 team variants; teams of 1–3 members). For exercising the pipeline only. |
| `scenarios/real/` | Real scenarios built from consenting participants by `python -m app.intake scenarios` (see [docs/data-collection.md](../docs/data-collection.md)). **Git-ignored: never commit.** |
| `reports/simulation_*/` | Label-free simulation study (coverage@5, violations, τ after a team change); LaTeX tables + figure. |
| `reports/joint_*/` | C2: joint multi-slot completion vs independent top-k vs exact optimum. |
| `scenarios/hybrid/` | **Hybrid** scenarios: real consenting participants mixed with synthetic profiles. Every person is labelled real or synthetic. Built by `python -m app.intake hybrid`. **Git-ignored.** Results on these always come with `real_only.json` (real candidates only) and `origin_check.json` (are real candidates ranked fairly against synthetic ones?). |
| `reports/market_*/` | C3: congestion-aware (min-cost flow) vs independent recommendation on synthetic marketplaces. |
| `reports/<run_id>/` | `report.md`, `run.json` and `split_manifest.json` for each evaluation run (`evaluate`). |

## Commands (run from `backend/`)

```bash
# regenerate the synthetic set
.venv/Scripts/python -m app.research.cli generate --out ../research/scenarios/synthetic
# full protocol: split → dev-only calibration → test metrics → ablations → robustness → reliability
.venv/Scripts/python -m app.research.cli evaluate --scenarios ../research/scenarios/real --out ../research/reports
# anonymised rating packets (rater view) and keys (coordinator only)
.venv/Scripts/python -m app.research.cli pool --scenarios ../research/scenarios/real --out ../research/judging
# label-free simulation study (no ratings needed)
.venv/Scripts/python -m app.research.cli simulate --scenarios ../research/scenarios/synthetic --out ../research/reports
# C2: joint completion of k open slots (greedy, (1-1/e) guarantee) vs independent top-k vs brute-force optimum
.venv/Scripts/python -m app.research.cli joint --scenarios ../research/scenarios/synthetic --out ../research/reports --k 2 3
# C3: congestion-aware recommendation across all open teams (min-cost flow), on N synthetic marketplaces
.venv/Scripts/python -m app.research.cli market --out ../research/reports --seeds 20 --q 2 --per-slot 3
# collaboration-network statistics (nodes, components, clustering, modularity) of a database
.venv/Scripts/python -m app.research.cli network --db assembl_demo
# C1: explainable-nudge field experiment, analysed per project (reads impressions + invitations from MONGODB_DB)
.venv/Scripts/python -m app.research.cli nudge --out ../research/reports/nudge             # real logs
.venv/Scripts/python -m app.research.cli nudge --out ../research/reports/nudge --simulate  # pipeline check only
```

Real data: collect with the Google Forms, import with `python -m app.intake import`, and build scenarios with `python -m app.intake scenarios`. The full walkthrough is in [docs/data-collection.md](../docs/data-collection.md).

`--encoder hashing` swaps in a fast, **non-semantic** test encoder. The report records which encoder produced it.

## Scenario format

```json
{
  "scenario_id": "R01", "base_project_id": "P1",
  "provenance": "real", "judgment_provenance": "human",
  "project": {"project_id": "P1", "title": "...", "description": "...",
              "requirements": [{"skill": "Node.js", "importance": 3, "desired_proficiency": 3, "mandatory": false}],
              "target_size": 4, "vacant_roles": ["Backend"], "synchronous": true, "min_shared_slots": 2,
              "weekly_hours": 10, "work_mode": "hybrid"},
  "team": [{"user_id": "t1", "skills": {"React": 3}, "availability": ["mon-eve"], "primary_roles": ["Frontend"]}],
  "candidates": [{"user_id": "c1", "skills": {"nodejs": 3}, "availability": null}],
  "judgments": [{"rater_id": "r1", "candidate_id": "c1", "rating": 2}]
}
```

- `availability: null` means not stated, and `[]` means stated: none.
- Unlisted skills count as not stated. Use `declared_absent` for an explicit "none".
- Ratings use the 0–3 scale: not / marginally / suitable / strongly suitable. Plan for at least 3 raters per scenario.

## Current status

**Human-judgment evaluation pending.** No real scenarios or human judgments exist yet. The intake pipeline is ready: it uses the `assembl_pilot` database and never `assembl_demo`.

**Label-free results (synthetic scenarios, real SBERT).** These need no ratings.

- **Joint completion, k=2 (41 scenarios), `joint_20261204T100745Z`:**
  - team coverage rises from 0.660 (independent top-2) to 0.750 (joint), a gain of +0.089 (95% CI [0.062, 0.120]); Wilcoxon p ≈ 1.7e-5
  - redundant sets fall from 23 to 4
  - greedy finds the exact optimum in 97.6% of scenarios; its worst ratio to the optimum is 0.991
- **Joint completion, k=3 (18 scenarios):** coverage rises from 0.682 to 0.774, a gain of +0.092 (95% CI [0.047, 0.140]), p = 0.002. Greedy is optimal in every scenario.

The run in `reports/` was produced with the real Sentence-BERT encoder on the synthetic set. Its header marks it **PIPELINE DEMONSTRATION – NOT RESEARCH EVIDENCE**. Its simulated ratings come from a rule that overlaps with Assembl's features, so its numbers say nothing about whether Assembl beats any baseline.
