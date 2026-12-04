"""The paper's Scenario A (Section 5.3): one definition, used two ways.

    python scripts/paper_scenario_a.py seed  http://127.0.0.1:8001   # create it in an IN-MEMORY backend (Figure 2)
    python scripts/paper_scenario_a.py ranks                          # rank X, Y, Z under M1-M5 offline

Team: a frontend developer and an ML developer building a placement-preparation
platform; REST APIs and a relational database are essential and uncovered.
Candidate X is an experienced React developer, candidate Y lists Node.js, REST
APIs and PostgreSQL, candidate Z is a designer. All people are fictional.
"""

from __future__ import annotations

import json
import sys

PASSWORD = "scenario-a-password"
EVENINGS = ["mon-eve", "tue-eve", "wed-eve", "thu-eve", "fri-eve", "sat-am"]

PEOPLE = {
    # handle: (display name, profile)
    "ananya": ("Ananya", dict(skills={"React": 3, "JavaScript": 3, "CSS": 3}, roles=["Frontend"],
                              interests=["edtech", "web development"],
                              projects=["Built the college club website in React"],
                              availability=EVENINGS, hours=10, mode="hybrid", year=3)),
    "rahul": ("Rahul", dict(skills={"Machine Learning": 4, "Python": 3, "Pandas": 3}, roles=["ML"],
                            interests=["machine learning"], projects=["Trained a resume-screening classifier"],
                            availability=EVENINGS[:4] + ["sun-pm"], hours=10, mode="hybrid", year=3)),
    "candidate_x": ("Candidate X", dict(skills={"React": 4, "TypeScript": 4, "Next.js": 3, "CSS": 4}, roles=["Frontend"],
                                        interests=["web development", "placement preparation"],
                                        projects=["Built an interview-practice web app in React and Next.js"],
                                        availability=["mon-eve", "tue-eve", "wed-eve", "thu-eve"], hours=10,
                                        mode="hybrid", year=4)),
    "candidate_y": ("Candidate Y", dict(skills={"Node.js": 3, "REST API Development": 3, "PostgreSQL": 3, "Docker": 2},
                                        roles=["Backend"], interests=["backend systems", "placement preparation"],
                                        projects=["Designed the REST API and PostgreSQL schema for a mock-test platform"],
                                        availability=["mon-eve", "tue-eve", "wed-eve", "sat-pm"], hours=8,
                                        mode="online", year=3)),
    "candidate_z": ("Candidate Z", dict(skills={"Figma": 3, "UI Design": 3}, roles=["Designer"],
                                        interests=["product design"], projects=["Redesigned the fest app"],
                                        availability=None, hours=6, mode="offline", year=2)),
}
TEAM = ["ananya", "rahul"]
CANDIDATES = ["candidate_x", "candidate_y", "candidate_z"]
PROJECT = {
    "title": "Placement-preparation platform",
    "description": "A web application that helps students prepare for campus placements with mock tests, "
                   "interview practice and progress analytics.",
    "opportunity_type": "hackathon",
    "requirements": [
        {"skill": "React", "importance": 2, "desired_proficiency": 3},
        {"skill": "Machine Learning", "importance": 2, "desired_proficiency": 3},
        {"skill": "REST API Development", "importance": 3, "desired_proficiency": 3},
        {"skill": "PostgreSQL", "importance": 3, "desired_proficiency": 2},
        {"skill": "UI Design", "importance": 1, "desired_proficiency": 2},
    ],
    "target_size": 4, "creator_role": "Frontend", "vacant_roles": ["Backend", "Designer"],
    "synchronous": True, "min_shared_slots": 3, "weekly_hours": 10, "work_mode": "hybrid",
}


def api_profile(p: dict) -> dict:
    return {"year": p["year"], "branch": "CSE", "visible": True,
            "skills": [{"label": k, "proficiency": v} for k, v in p["skills"].items()],
            "primary_roles": p["roles"], "interests": p["interests"],
            "projects": [{"title": t, "summary": "", "contribution": ""} for t in p["projects"]],
            "availability": p["availability"], "weekly_hours": p["hours"], "work_mode": p["mode"]}


def seed(base: str) -> str:
    import httpx

    clients: dict[str, tuple] = {}
    for handle, (name, prof) in PEOPLE.items():
        c = httpx.Client(base_url=base, timeout=120)
        r = c.post("/api/v1/auth/register", json={"email": f"{handle}@example.edu", "password": PASSWORD,
                                                   "display_name": name, "handle": handle, "accept_terms": True})
        r.raise_for_status()
        csrf, uid = r.json()["csrf_token"], r.json()["user"]["id"]
        c.put("/api/v1/profiles/me", json=api_profile(prof), headers={"X-CSRF-Token": csrf}).raise_for_status()
        clients[handle] = (c, csrf, uid)
    owner, ocsrf, _ = clients["ananya"]
    project = owner.post("/api/v1/projects", json=PROJECT, headers={"X-CSRF-Token": ocsrf}).json()
    for handle in TEAM[1:]:
        c, csrf, uid = clients[handle]
        inv = owner.post(f"/api/v1/projects/{project['id']}/invitations", json={"candidate_id": uid, "role": None,
                                                                              "message": ""},
                         headers={"X-CSRF-Token": ocsrf}).json()
        c.post(f"/api/v1/invitations/{inv['id']}/accept", json={}, headers={"X-CSRF-Token": csrf}).raise_for_status()
    return project["id"]


def scenario_dict() -> dict:
    """The same people and project in the research-scenario format. The texts built from
    it are identical to the ones the app builds, so f_sem matches the running system."""
    def prof(handle: str) -> dict:
        p = PEOPLE[handle][1]
        return {"user_id": handle, "skills": p["skills"], "year": p["year"], "branch": "CSE",
                "primary_roles": p["roles"], "interests": p["interests"], "project_summaries": p["projects"],
                "availability": p["availability"], "weekly_hours": p["hours"], "work_mode": p["mode"]}

    vacant = [r for r in PROJECT["vacant_roles"] if r.lower() != PROJECT["creator_role"].lower()]
    return {"scenario_id": "scenario-A", "base_project_id": "scenario-A", "provenance": "synthetic",
            "project": {"project_id": "scenario-A", **{k: v for k, v in PROJECT.items() if k not in ("creator_role",)},
                        "vacant_roles": vacant},
            "team": [prof(h) for h in TEAM], "candidates": [prof(h) for h in CANDIDATES]}


def ranks() -> dict:
    from app.core.config import get_settings
    from app.domain.engine import rank_candidates
    from app.domain.models import RecommendationRequest
    from app.domain.scoring import INITIAL_WEIGHTS
    from app.research.methods import M4_WEIGHTS, eligible_pool, m1_scores, m2_scores, run_methods
    from app.research.runner import Evaluator
    from app.research.scenario import scenario_from_dict
    from app.services.embeddings import build_encoder

    s = scenario_from_dict(scenario_dict())
    pool, _ = eligible_pool(s)
    ev = Evaluator(build_encoder("sbert", get_settings().embedding_model))
    sem = ev.semantic(s, pool)
    orders = run_methods(s, pool, sem)

    def engine(w):
        res = rank_candidates(RecommendationRequest(s.project, s.team, tuple(pool), sem), w, require_unit_sum=False)
        return {r.candidate_id: round(r.score, 3) for r in res.ranked}

    scores = {"M1": m1_scores(s.project, pool), "M2": m2_scores(s.project, pool),
              "M3": dict(sem), "M4": engine(M4_WEIGHTS), "M5": engine(INITIAL_WEIGHTS)}
    names = {h: PEOPLE[h][0] for h in CANDIDATES}
    out = {m: [{"rank": i + 1, "candidate": names[c], "score": round(scores[m][c], 3)} for i, c in enumerate(order)]
           for m, order in orders.items()}
    out["encoder"] = ev.encoder.model_id
    return out


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "seed":
        print(seed(sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8001"))
    else:
        print(json.dumps(ranks(), indent=1))
