"""Research command line.

    python -m app.research.cli generate --out ../research/scenarios/synthetic
    python -m app.research.cli evaluate --scenarios ../research/scenarios/synthetic --out ../research/reports
    python -m app.research.cli pool --scenarios <dir> --out ../research/judging

``--encoder hashing`` swaps in the non-semantic test encoder (fast, offline);
reports record which encoder produced them.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.core.config import get_settings
from app.services.embeddings import build_encoder

from .methods import eligible_pool, run_methods
from .pooling import build_pool, judging_packet
from .report import render_markdown
from .runner import EvalConfig, Evaluator
from .scenario import load_scenarios
from .synthetic import generate


def _load(a) -> list:
    """Load scenarios; with --real-only keep only the real candidates of hybrid scenarios."""
    from .hybrid_eval import real_only

    scenarios = load_scenarios([Path(p) for p in a.scenarios])
    if getattr(a, "real_only", False):
        scenarios = real_only(scenarios)
        print(f"--real-only: {len(scenarios)} scenario(s) with at least one real candidate")
    return scenarios


def _hybrid_extras(a, scenarios, ev, out: Path, run) -> None:
    """For hybrid data: also write the real-candidates-only result and the origin-fairness check."""
    from .hybrid_eval import has_hybrid, origin_check, real_only

    if getattr(a, "real_only", False) or not has_hybrid(scenarios):
        return
    check = origin_check(scenarios, ev)
    (out / "origin_check.json").write_text(json.dumps(check, indent=1, default=str), encoding="utf-8")
    d = check["difference_top5_minus_pool"]
    if d["mean"] is not None:
        print(f"origin check: real share top-5 minus pool = {d['mean']:+.3f} [{d['low']:+.3f}, {d['high']:+.3f}] "
              f"over {check['scenarios']} hybrid scenario(s)")
    subset = real_only(scenarios)
    if subset:
        (out / "real_only.json").write_text(json.dumps(run(subset), indent=1, default=str), encoding="utf-8")
        print(f"wrote real-candidates-only result for {len(subset)} scenario(s): {out / 'real_only.json'}")


def _encoder(name: str | None):
    s = get_settings()
    return build_encoder(name or s.embedding_backend, s.embedding_model)


def cmd_generate(a) -> None:
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    scenarios = generate(seed=a.seed, simulate_judgments=not a.no_judgments)
    path = out / "synthetic_scenarios.json"
    path.write_text(json.dumps({"_notice": "SYNTHETIC DATA - not real students; simulated ratings are not human judgments.",
                                "scenarios": scenarios}, indent=1), encoding="utf-8")
    print(f"wrote {len(scenarios)} synthetic scenarios to {path}")


def cmd_evaluate(a) -> None:
    scenarios = _load(a)
    ev = Evaluator(_encoder(a.encoder))
    run = ev.evaluate(scenarios, EvalConfig(seed=a.seed, grid_step=a.step, calibrate=not a.no_calibrate,
                                            run_robustness=not a.no_robustness))
    out = Path(a.out) / run["run_id"]
    out.mkdir(parents=True, exist_ok=True)
    (out / "run.json").write_text(json.dumps(run, indent=1, default=str), encoding="utf-8")
    (out / "report.md").write_text(render_markdown(run), encoding="utf-8")
    (out / "split_manifest.json").write_text(json.dumps(run["split"], indent=1), encoding="utf-8")
    print(f"status: {run['status']}")
    for w in run["warnings"]:
        print("WARNING:", w)
    print(f"report: {out / 'report.md'}")


def cmd_pool(a) -> None:
    scenarios = load_scenarios([Path(p) for p in a.scenarios])
    ev = Evaluator(_encoder(a.encoder))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for s in scenarios:
        pool, _ = eligible_pool(s)
        ranks = run_methods(s, pool, ev.semantic(s, pool))
        ids = build_pool(ranks, [c.user_id for c in pool], top_n=10, extra=a.extra, seed=a.seed)
        packet = judging_packet(s, ids)
        key = packet.pop("_label_to_candidate")
        (out / f"{s.scenario_id}.packet.json").write_text(json.dumps(packet, indent=1), encoding="utf-8")
        (out / f"{s.scenario_id}.key.json").write_text(json.dumps(key, indent=1), encoding="utf-8")
    print(f"wrote judging packets (rater view) and keys (coordinator only) for {len(scenarios)} scenarios to {out}")


def cmd_simulate(a) -> None:
    from datetime import datetime, timezone

    from .simulation import figure3, latex_tables, run_simulation

    scenarios = _load(a)
    ev = Evaluator(_encoder(a.encoder))
    sim = run_simulation(scenarios, ev)
    out = Path(a.out) / ("simulation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    out.mkdir(parents=True, exist_ok=True)
    (out / "simulation.json").write_text(json.dumps(sim, indent=1, default=str), encoding="utf-8")
    (out / "tables.tex").write_text(latex_tables(sim), encoding="utf-8")
    figs = figure3(sim, str(out / "figure3_label_free"))
    print(f"wrote {out / 'simulation.json'}, {out / 'tables.tex'}, " + ", ".join(figs))
    _hybrid_extras(a, scenarios, ev, out, lambda sub: run_simulation(sub, ev))


def cmd_joint(a) -> None:
    from datetime import datetime, timezone

    from .joint_eval import figure, latex_table, run_joint_eval

    scenarios = _load(a)
    ev = Evaluator(_encoder(a.encoder))
    res = run_joint_eval(scenarios, ev, ks=tuple(a.k), lam=a.lam)
    out = Path(a.out) / ("joint_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    out.mkdir(parents=True, exist_ok=True)
    (out / "joint.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    (out / "table_joint.tex").write_text(latex_table(res), encoding="utf-8")
    figs = figure(res, str(out / "figure_joint"))
    print(f"wrote {out / 'joint.json'}, {out / 'table_joint.tex'}, " + ", ".join(figs))
    _hybrid_extras(a, scenarios, ev, out, lambda sub: run_joint_eval(sub, ev, ks=tuple(a.k), lam=a.lam))


def cmd_market(a) -> None:
    import asyncio
    from datetime import datetime, timezone

    from .market_eval import figure, latex_table, run_market_eval

    res = asyncio.run(run_market_eval(_encoder(a.encoder), seeds=list(range(1, a.seeds + 1)), q=a.q, per_slot=a.per_slot))
    out = Path(a.out) / ("market_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    out.mkdir(parents=True, exist_ok=True)
    (out / "market.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    (out / "table_market.tex").write_text(latex_table(res), encoding="utf-8")
    figs = figure(res, str(out / "figure_market"))
    s = res["summary"]
    for k in ("exposure_gini", "pool_reach", "max_load", "wasted_share", "filled_round1", "filled_round3", "mean_coverage"):
        print(f"{k:15s} independent={s[k]['independent']['mean']:.3f}  balanced={s[k]['balanced']['mean']:.3f}  "
              f"p={s[k]['wilcoxon'].get('p_value')}")
    print(f"price of balance={s['price_of_balance']['mean']:.3f}  median solve={s['solve_ms_median']:.1f} ms")
    print(f"wrote {out / 'market.json'}, {out / 'table_market.tex'}, " + ", ".join(figs))


def cmd_network(a) -> None:
    import asyncio

    from app.db.mongo import create_client
    from app.services.network import build_graph, describe

    s = get_settings()
    client = create_client(s.mongodb_url)
    res = {"database": a.db, **describe(asyncio.run(build_graph(client[a.db])))}
    if a.db == "assembl_demo":
        res["notice"] = "SYNTHETIC demo data: describes the generator, not real students."
    print(json.dumps(res, indent=1))
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(res, indent=1), encoding="utf-8")


def cmd_nudge(a) -> None:
    import asyncio

    from app.db.mongo import create_client

    from .nudge_analysis import analyze, load_from_db, simulate_logs

    if a.simulate:
        imps, invs = simulate_logs()
        source = "SIMULATED logs (pipeline dry run, not evidence)"
    else:
        s = get_settings()
        client = create_client(s.mongodb_url)
        imps, invs = asyncio.run(load_from_db(client[s.mongodb_db]))
        source = f"database {s.mongodb_db}"
    report = {"source": source, **analyze(imps, invs)}
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "nudge_report.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    print(f"source: {source}; projects per arm: {report['projects_per_arm']}")
    for m, c in report["comparisons"].items():
        d = c["difference_explained_minus_ranked_only"]
        p = (c["mann_whitney"] or {}).get("p_value")
        print(f"  {m:<24} explained-ranked_only = {d['diff']}  CI [{d['low']}, {d['high']}]  p = {p}")
    for w in report["warnings"]:
        print("WARNING:", w)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="assembl-research")
    sub = p.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate", help="write synthetic scenarios (clearly labelled)")
    g.add_argument("--out", required=True)
    g.add_argument("--seed", type=int, default=42)
    g.add_argument("--no-judgments", action="store_true", help="omit simulated ratings")
    g.set_defaults(fn=cmd_generate)
    e = sub.add_parser("evaluate", help="run the full evaluation protocol")
    e.add_argument("--real-only", action="store_true", help="hybrid data: keep only real candidates")
    e.add_argument("--scenarios", nargs="+", required=True)
    e.add_argument("--out", required=True)
    e.add_argument("--seed", type=int, default=13)
    e.add_argument("--step", type=float, default=0.1)
    e.add_argument("--encoder", choices=["sbert", "hashing"])
    e.add_argument("--no-calibrate", action="store_true")
    e.add_argument("--no-robustness", action="store_true")
    e.set_defaults(fn=cmd_evaluate)
    po = sub.add_parser("pool", help="build anonymised judging packets")
    po.add_argument("--scenarios", nargs="+", required=True)
    po.add_argument("--out", required=True)
    po.add_argument("--seed", type=int, default=0)
    po.add_argument("--extra", type=int, default=3)
    po.add_argument("--encoder", choices=["sbert", "hashing"])
    po.set_defaults(fn=cmd_pool)
    si = sub.add_parser("simulate", help="label-free simulation study (no suitability judgments) + LaTeX tables + Figure 3")
    si.add_argument("--real-only", action="store_true", help="hybrid data: keep only real candidates")
    si.add_argument("--scenarios", nargs="+", required=True)
    si.add_argument("--out", required=True)
    si.add_argument("--encoder", choices=["sbert", "hashing"])
    si.set_defaults(fn=cmd_simulate)
    jo = sub.add_parser("joint", help="joint multi-slot completion vs independent top-k vs exact optimum (label-free)")
    jo.add_argument("--real-only", action="store_true", help="hybrid data: keep only real candidates")
    jo.add_argument("--scenarios", nargs="+", required=True)
    jo.add_argument("--out", required=True)
    jo.add_argument("--k", type=int, nargs="+", default=[2, 3])
    jo.add_argument("--lam", type=float, default=0.5)
    jo.add_argument("--encoder", choices=["sbert", "hashing"])
    jo.set_defaults(fn=cmd_joint)
    ma = sub.add_parser("market", help="C3: congestion-aware (min-cost flow) vs independent recommendation, label-free")
    ma.add_argument("--out", required=True)
    ma.add_argument("--seeds", type=int, default=10, help="number of synthetic marketplaces")
    ma.add_argument("--q", type=int, default=2, help="teams a candidate is featured to at most")
    ma.add_argument("--per-slot", type=int, default=3, help="featured candidates per open slot (L)")
    ma.add_argument("--encoder", choices=["sbert", "hashing"])
    ma.set_defaults(fn=cmd_market)

    ne = sub.add_parser("network", help="collaboration-network statistics of a database")
    ne.add_argument("--db", required=True)
    ne.add_argument("--out")
    ne.set_defaults(fn=cmd_network)

    nu = sub.add_parser("nudge", help="analyse the explainable-nudge experiment (impressions + invitations)")
    nu.add_argument("--out", required=True)
    nu.add_argument("--simulate", action="store_true", help="dry run on clearly labelled simulated logs")
    nu.set_defaults(fn=cmd_nudge)
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
