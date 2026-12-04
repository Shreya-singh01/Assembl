# Paper materials (demo / work-in-progress submission)

| File | What it is |
|---|---|
| `assembl_revisions.tex` | Revised LaTeX, block by block, each marked with where it goes in the current PDF |
| `tables.tex` | Tables 2–4: method comparison and ablations (means with 95% bootstrap CIs) and the paired Wilcoxon tests, generated |
| `figures/figure2_recommendation_card.png` | Figure 2: Scenario A recommendation card from the running system |
| `figures/figure2b_candidate_x_card.png` | Supporting image: candidate X's card (ranked last) |
| `figures/figure3_label_free.pdf` / `.png` | Figure 3: coverage, constraint violations and Kendall's τ by method |

## What the results are, and aren't

- Computed on **60 synthetic scenarios** and limited to **label-free** measures: added coverage, constraint violations, mandatory violations, response time, and behavioural checks.
- **No NDCG@5 or Precision@5.** Those need human judgments; simulated ratings would make the comparison circular.
- **No calibrated weights.** All Assembl variants use the paper's initial weights.

## Reproducing

From `backend/`:

```bash
# Tables 2-3 and Figure 3 (writes research/reports/simulation_<timestamp>/)
python -m app.research.cli simulate --scenarios ../research/scenarios/synthetic --out ../research/reports
```

Figure 2 needs an isolated in-memory backend plus a Vite dev server pointing at it:

```bash
MONGODB_URL=memory:// CORS_ORIGINS=http://localhost:5174 uvicorn app.main:app --port 8001
# in frontend/:  VITE_DEV_BACKEND=http://127.0.0.1:8001 npx vite --port 5174
python scripts/paper_scenario_a.py seed http://127.0.0.1:8001     # prints the project id
# in frontend/:  node scripts/paper_figure2.mjs http://localhost:5174 <project-id> ../paper/figures
```

Scenario A ranks under every method (`tab:scenarioA` in the revisions), offline and with the same texts as the app:

```bash
PYTHONPATH=. python scripts/paper_scenario_a.py ranks
```

Source numbers: `research/reports/simulation_20261106T105911Z/simulation.json`. Hardware: AMD Ryzen (AMD64 family 23), Windows, Python 3.10, CPU only.
