"""HYBRID research scenarios: a few real responses + synthetic profiles.

While real responses are few, two kinds of hybrid scenario make them usable:

1. Real team + mixed pool: every real team scenario (from `build_real_scenarios`)
   keeps its real team and real same-college candidates, and is topped up
   with synthetic candidates to `pool_size`, so its top-5 is not trivial.
2. Synthetic team + real candidates: every consenting real student is added
   to the candidate pool of each synthetic scenario, so the few real profiles
   take part in many rankings.

Every team member and candidate is labelled `real` or `synthetic`
(`team_origin` / `candidate_origin`), synthetic ids start with `synth-`, and
the real side uses only the salted pseudonyms, never names or e-mails. The
research CLI reports every result also for the real candidates alone.
"""

from __future__ import annotations

import copy
import json
import random
from pathlib import Path
from typing import Any

from app.research.scenario import scenario_from_dict
from app.synthdata.people import make_students

from .scenarios import _pseudo, _student, build_real_scenarios
from .store import pseudonym_salt

SYNTH_SEED = 2027          # fixed: the same synthetic people every time
SYNTH_POPULATION = 400


def synthetic_people(n: int = SYNTH_POPULATION, seed: int = SYNTH_SEED) -> list[dict[str, Any]]:
    """Visible synthetic students with at least one skill, in scenario-dict form."""
    out = []
    for s in make_students(n, seed):
        p = s.profile
        if not p["visible"] or not s.canonical_skills:
            continue
        out.append({
            "user_id": f"synth-{seed}-{s.index:04d}",
            "skills": dict(s.canonical_skills),
            "declared_absent": list(p.get("declared_absent") or []),
            "year": p.get("year"), "branch": p.get("branch"),
            "primary_roles": list(p.get("primary_roles") or []), "secondary_roles": list(p.get("secondary_roles") or []),
            "interests": list(p.get("interests") or []),
            "project_summaries": [" ".join(x for x in (pr.get("title", ""), pr.get("contribution", "")) if x)
                                  for pr in p.get("projects") or []],
            "availability": p.get("availability"), "weekly_hours": p.get("weekly_hours"), "work_mode": p.get("work_mode"),
        })
    return out


def _counts(sc: dict[str, Any]) -> dict[str, Any]:
    c, t = sc["candidate_origin"].values(), sc["team_origin"].values()
    return {"scenario_id": sc["scenario_id"], "team_real": sum(o == "real" for o in t),
            "team_synthetic": sum(o == "synthetic" for o in t), "candidates_real": sum(o == "real" for o in c),
            "candidates_synthetic": sum(o == "synthetic" for o in c)}


async def build_hybrid_scenarios(db, *, pool_size: int = 30, synthetic_paths: list[Path] | None = None
                                 ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Returns (scenarios, per-scenario counts, warnings)."""
    real_scenarios, warnings = await build_real_scenarios(db)
    people = synthetic_people()
    scenarios: list[dict[str, Any]] = []

    # 1. real teams, pools topped up with synthetic candidates
    for rs in real_scenarios:
        sc = copy.deepcopy(rs)
        have = len(sc["candidates"])
        rng = random.Random(f"{SYNTH_SEED}:{rs['scenario_id']}")
        extra = rng.sample(people, k=min(max(0, pool_size - have), len(people)))
        sc.update(scenario_id="HYB-" + rs["scenario_id"], provenance="hybrid",
                  notes="Real team and real candidates; topped up with synthetic candidates (ids synth-*).",
                  candidates=[*sc["candidates"], *extra],
                  team_origin={m["user_id"]: "real" for m in sc["team"]},
                  candidate_origin={**{c["user_id"]: "real" for c in sc["candidates"][:have]},
                                    **{c["user_id"]: "synthetic" for c in extra}})
        scenarios.append(sc)

    # 2. synthetic teams, pools extended with every consenting real student
    if synthetic_paths:
        salt = await pseudonym_salt(db)
        real_people = [_student(d, _pseudo(salt, "student", d["email"]))
                       async for d in db.intake_students.find({"consent.research_use": True}).sort("email", 1)]
        if not real_people:
            warnings.append("no consenting real students: synthetic scenarios were not extended")
        else:
            for path in synthetic_paths:
                files = sorted(path.glob("*.json")) if path.is_dir() else [path]
                for f in files:
                    data = json.loads(f.read_text(encoding="utf-8"))
                    for raw in (data if isinstance(data, list) else data.get("scenarios", [data])):
                        sc = copy.deepcopy(raw)
                        sc.update(scenario_id="HYB-" + raw["scenario_id"], provenance="hybrid",
                                  notes="Synthetic team and candidates; real consenting students added as candidates.",
                                  candidates=[*sc["candidates"], *real_people],
                                  team_origin={m["user_id"]: "synthetic" for m in sc["team"]},
                                  candidate_origin={**{c["user_id"]: "synthetic" for c in raw["candidates"]},
                                                    **{p["user_id"]: "real" for p in real_people}})
                        scenarios.append(sc)

    for sc in scenarios:
        scenario_from_dict(sc)  # validate (labels complete, ids unique within the pool)
    return scenarios, [_counts(sc) for sc in scenarios], warnings
