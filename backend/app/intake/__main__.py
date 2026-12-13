"""Real-data intake CLI. Run from backend/; connects to MONGODB_URL from backend/.env.

    python -m app.intake import --db assembl_pilot --kind student --csv students.csv [--dry-run]
    python -m app.intake import --db assembl_pilot --kind team    --csv teams.csv    [--dry-run]
    python -m app.intake summary   --db assembl_pilot
    python -m app.intake withdraw  --db assembl_pilot --email someone@college.edu
    python -m app.intake scenarios --db assembl_pilot --out ../research/scenarios/real [--import-to-db] [--packets]
    python -m app.intake ratings   --db assembl_pilot --csv ratings.csv
    python -m app.intake hybrid    --db assembl_pilot --out ../research/scenarios/hybrid
                                   [--pool-size 30] [--into-synthetic ../research/scenarios/synthetic]
                                   [--import-to-db] [--packets]
    python -m app.intake publish-demo --db assembl_pilot      (real respondents as no-login profiles)
    python -m app.intake sample-csv --kind student|team --out file.csv     (SYNTHETIC, for testing)

The database is always named explicitly with --db. Writing to assembl_demo is refused,
so real responses can never mix with synthetic data.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import sys
from pathlib import Path

from app.core.config import get_settings
from app.db.mongo import create_client, ensure_indexes, is_memory_client

from . import store
from .google_form import parse_csv
from .scenarios import build_real_scenarios

FORBIDDEN_DBS = {"assembl_demo"}


def _db(name: str):
    if name in FORBIDDEN_DBS:
        sys.exit(f"refusing to write real-study data into '{name}' (synthetic demo database)")
    client = create_client(get_settings().mongodb_url)
    return client, client[name]


async def cmd_import(a) -> None:
    text = Path(a.csv).read_text(encoding="utf-8-sig")
    rows = parse_csv(text, a.kind)
    ok = [r for r in rows if r.record]
    bad = [r for r in rows if not r.record]
    print(f"{len(rows)} rows: {len(ok)} valid, {len(bad)} rejected")
    for r in bad:
        print(f"  line {r.line}: " + "; ".join(r.problems))
    adjusted = [r for r in ok if r.notes]
    if adjusted:
        print(f"{len(adjusted)} accepted row(s) were adjusted (kept with the record as import_notes):")
        for r in adjusted:
            print(f"  line {r.line}: " + "; ".join(r.notes))
    if a.dry_run:
        print("dry run: nothing written")
        return
    client, db = _db(a.db)
    await ensure_indexes(db, memory=is_memory_client(client))
    saved = 0
    for r in ok:
        try:
            await (store.save_student if a.kind == "student" else store.save_team)(db, r.record)
            saved += 1
        except ValueError as exc:
            print(f"  line {r.line}: {exc}")
    print(f"saved {saved} {a.kind} record(s) into {a.db}")
    client.close()


async def cmd_summary(a) -> None:
    client, db = _db(a.db)
    print(json.dumps(await store.summary(db), indent=1))
    client.close()


async def cmd_withdraw(a) -> None:
    client, db = _db(a.db)
    print(json.dumps(await store.withdraw(db, a.email), indent=1))
    client.close()


async def cmd_scenarios(a) -> None:
    client, db = _db(a.db)
    scenarios, warnings = await build_real_scenarios(db)
    for w in warnings:
        print("WARNING:", w)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "real_scenarios.json"
    path.write_text(json.dumps({"_notice": "REAL, consenting participants; pseudonymous ids; do not share raw.",
                                "scenarios": scenarios}, indent=1), encoding="utf-8")
    print(f"wrote {len(scenarios)} real scenario(s) to {path}")
    if a.import_to_db and scenarios:
        from app.services import research as research_svc

        ids = await research_svc.import_scenarios(db, scenarios, {"_id": None})
        print(f"imported {len(ids)} scenario(s) into {a.db}.research_scenarios")
        if a.packets:
            from app.services.embeddings import build_encoder

            s = get_settings()
            enc = build_encoder(s.embedding_backend, s.embedding_model)
            for sid in ids:
                await research_svc.build_packet(db, enc, sid)
            print(f"built {len(ids)} rating packet(s); raters can now rate in the app")
    client.close()


async def _import_scenarios(db, a, scenarios: list[dict]) -> None:
    from app.services import research as research_svc

    ids = await research_svc.import_scenarios(db, scenarios, {"_id": None})
    print(f"imported {len(ids)} scenario(s) into {a.db}.research_scenarios")
    if a.packets:
        from app.services.embeddings import build_encoder

        s = get_settings()
        enc = build_encoder(s.embedding_backend, s.embedding_model)
        for sid in ids:
            await research_svc.build_packet(db, enc, sid)
        print(f"built {len(ids)} rating packet(s)")


async def cmd_hybrid(a) -> None:
    from .hybrid import build_hybrid_scenarios

    client, db = _db(a.db)
    synth = [Path(p) for p in a.into_synthetic] if a.into_synthetic else None
    scenarios, counts, warnings = await build_hybrid_scenarios(db, pool_size=a.pool_size, synthetic_paths=synth)
    for w in warnings:
        print("WARNING:", w)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "hybrid_scenarios.json"
    path.write_text(json.dumps({"_notice": "HYBRID: real consenting participants (pseudonymous ids) mixed with "
                                           "SYNTHETIC profiles (ids synth-*). Do not share raw.",
                                "scenarios": scenarios}, indent=1), encoding="utf-8")
    real_c = sum(c["candidates_real"] for c in counts)
    syn_c = sum(c["candidates_synthetic"] for c in counts)
    print(f"wrote {len(scenarios)} hybrid scenario(s) to {path}")
    print(f"  real-team scenarios: {sum(c['team_real'] > 0 for c in counts)}; "
          f"synthetic-team scenarios with real candidates: {sum(c['team_real'] == 0 for c in counts)}")
    print(f"  candidate slots: {real_c} real, {syn_c} synthetic")
    with (out / "hybrid_counts.csv").open("w", newline="", encoding="utf-8") as fh:  # not .json: keeps the
        w = csv.DictWriter(fh, fieldnames=list(counts[0]) if counts else ["scenario_id"])  # folder loadable
        w.writeheader()
        w.writerows(counts)
    if a.import_to_db and scenarios:
        await _import_scenarios(db, a, scenarios)
    client.close()


async def cmd_publish_demo(a) -> None:
    from .demo import publish_demo

    client, db = _db(a.db)
    await ensure_indexes(db, memory=is_memory_client(client))
    encoder = None
    if not a.no_embeddings:
        from app.services.embeddings import build_encoder

        s = get_settings()
        encoder = build_encoder(s.embedding_backend, s.embedding_model)
    print(json.dumps(await publish_demo(db, encoder), indent=1))
    print(f"run the app with MONGODB_DB={a.db} to browse them next to the synthetic students")
    client.close()


async def cmd_ratings(a) -> None:
    """Offline ratings: CSV with columns rater_email, scenario_id, candidate_label (C01...), rating (0-3)."""
    client, db = _db(a.db)
    salt = await store.pseudonym_salt(db)
    rows = list(csv.DictReader(Path(a.csv).read_text(encoding="utf-8-sig").splitlines()))
    stored, problems = 0, []
    for i, r in enumerate(rows, start=2):
        scen = await db.research_scenarios.find_one({"_id": r.get("scenario_id", "").strip()}, {"packet_key": 1})
        label, rating = r.get("candidate_label", "").strip(), r.get("rating", "").strip()
        if not scen or label not in (scen.get("packet_key") or {}):
            problems.append(f"line {i}: unknown scenario or candidate label")
            continue
        if rating not in {"0", "1", "2", "3"}:
            problems.append(f"line {i}: rating must be 0-3")
            continue
        rater = "rater-" + hashlib.sha256(f"{salt}:rater:{r['rater_email'].strip().lower()}".encode()).hexdigest()[:10]
        await db.judgments.update_one(
            {"scenario_id": scen["_id"], "candidate_id": scen["packet_key"][label], "rater_id": rater},
            {"$set": {"rating": int(rating), "source": "offline_csv"}}, upsert=True)
        stored += 1
    for p in problems:
        print(p)
    print(f"stored {stored} rating(s); {len(problems)} problem(s)")
    client.close()


def cmd_sample(a) -> None:
    from .sample import student_csv, team_csv

    text = student_csv(a.n) if a.kind == "student" else team_csv(a.n)
    Path(a.out).write_text(text, encoding="utf-8")
    print(f"wrote SYNTHETIC {a.kind} form CSV to {a.out}")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m app.intake")
    sub = p.add_subparsers(dest="cmd", required=True)
    im = sub.add_parser("import")
    im.add_argument("--db", required=True)
    im.add_argument("--kind", choices=["student", "team"], required=True)
    im.add_argument("--csv", required=True)
    im.add_argument("--dry-run", action="store_true")
    su = sub.add_parser("summary")
    su.add_argument("--db", required=True)
    wd = sub.add_parser("withdraw")
    wd.add_argument("--db", required=True)
    wd.add_argument("--email", required=True)
    sc = sub.add_parser("scenarios")
    sc.add_argument("--db", required=True)
    sc.add_argument("--out", required=True)
    sc.add_argument("--import-to-db", action="store_true")
    sc.add_argument("--packets", action="store_true")
    hy = sub.add_parser("hybrid", help="real + synthetic research scenarios (every person labelled)")
    hy.add_argument("--db", required=True)
    hy.add_argument("--out", required=True)
    hy.add_argument("--pool-size", type=int, default=30, help="top real-team pools up to this many candidates")
    hy.add_argument("--into-synthetic", nargs="*", help="synthetic scenario files/dirs to add real candidates to")
    hy.add_argument("--import-to-db", action="store_true")
    hy.add_argument("--packets", action="store_true")
    pd = sub.add_parser("publish-demo", help="show consenting real respondents as (no-login) profiles in this database")
    pd.add_argument("--db", required=True)
    pd.add_argument("--no-embeddings", action="store_true", help="skip pre-computing profile embeddings")
    ra = sub.add_parser("ratings")
    ra.add_argument("--db", required=True)
    ra.add_argument("--csv", required=True)
    sa = sub.add_parser("sample-csv")
    sa.add_argument("--kind", choices=["student", "team"], required=True)
    sa.add_argument("--out", required=True)
    sa.add_argument("--n", type=int, default=30)
    a = p.parse_args(argv)
    if a.cmd == "sample-csv":
        cmd_sample(a)
        return
    if getattr(a, "db", None) in FORBIDDEN_DBS and not (a.cmd == "import" and a.dry_run):
        sys.exit(f"refusing to write real-study data into '{a.db}' (synthetic demo database)")
    handler = {"import": cmd_import, "summary": cmd_summary, "withdraw": cmd_withdraw, "scenarios": cmd_scenarios,
               "ratings": cmd_ratings, "hybrid": cmd_hybrid, "publish-demo": cmd_publish_demo}[a.cmd]
    asyncio.run(handler(a))


if __name__ == "__main__":
    main()
