"""Refresh the SYNTHETIC research data in the demo database (MONGODB_DB=assembl_demo).

Replaces the synthetic scenarios with the current generator output, rebuilds
rating packets for the first few, and replaces the stored demonstration run
with a fresh one. Refuses to touch any database other than assembl_demo.

    python scripts/refresh_demo_research.py [--packets 3] [--no-eval]
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from app.core.config import get_settings
from app.db.mongo import create_client, ensure_indexes, is_memory_client
from app.research.report import render_markdown
from app.research.runner import EvalConfig, Evaluator
from app.research.synthetic import generate
from app.services import research as research_svc
from app.services.auth import now
from app.services.embeddings import build_encoder


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--packets", type=int, default=3)
    ap.add_argument("--no-eval", action="store_true")
    a = ap.parse_args()
    s = get_settings()
    if s.mongodb_db != "assembl_demo":
        sys.exit(f"refusing: this script only refreshes assembl_demo (current: {s.mongodb_db})")
    client = create_client(s.mongodb_url)
    db = client[s.mongodb_db]
    await ensure_indexes(db, memory=is_memory_client(client))
    encoder = build_encoder(s.embedding_backend, s.embedding_model)

    old = [d["_id"] async for d in db.research_scenarios.find({"provenance": "synthetic"}, {"_id": 1})]
    await db.judgments.delete_many({"scenario_id": {"$in": old}})
    await db.research_scenarios.delete_many({"_id": {"$in": old}})
    scenarios = generate(seed=42)
    ids = await research_svc.import_scenarios(db, scenarios, {"_id": None})
    for sid in ids[: a.packets]:
        await research_svc.build_packet(db, encoder, sid)
    print(f"scenarios: {len(ids)} imported, {a.packets} packets built")

    if not a.no_eval:
        loaded = await research_svc._load(db)  # same loader the app's "Run evaluation" uses
        run = await asyncio.to_thread(lambda: Evaluator(encoder).evaluate(loaded, EvalConfig()))
        await db.evaluation_runs.delete_many({"synthetic": True})
        await db.evaluation_runs.insert_one({
            "_id": run["run_id"], "state": "complete", "run_id": run["run_id"], "status": run["status"],
            "is_research_evidence": run["is_research_evidence"], "warnings": run["warnings"],
            "dataset": run["dataset"], "report": run, "markdown": render_markdown(run),
            "created_at": now(), "finished_at": now(), "synthetic": True})
        print(f"evaluation run {run['run_id']} stored (status: {run['status']})")
    client.close()


if __name__ == "__main__":
    asyncio.run(main())
