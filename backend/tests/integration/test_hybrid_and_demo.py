"""Mixing real (study-form) and synthetic data: hybrid research scenarios and the live demo."""

import json

import pytest
from bson import ObjectId
from mongomock_motor import AsyncMongoMockClient

from app.db.mongo import ensure_indexes
from app.intake import store
from app.intake.demo import publish_demo
from app.intake.google_form import parse_csv
from app.intake.hybrid import build_hybrid_scenarios
from app.intake.sample import student_csv, team_csv
from app.research.hybrid_eval import origin_check, real_only
from app.research.runner import Evaluator
from app.research.scenario import load_scenarios, scenario_from_dict
from app.research.synthetic import generate
from app.services.embeddings import HashingEncoder
from tests.integration.conftest import profile, project_payload


async def _intake(db, n=12, teams=2):
    # the sample CSVs stand in for real responses here
    for r in parse_csv(student_csv(n), "student"):
        await store.save_student(db, r.record)
    for r in parse_csv(team_csv(n, teams), "team"):
        await store.save_team(db, r.record)


@pytest.fixture
async def intake_db():
    d = AsyncMongoMockClient(tz_aware=True)["hybrid_test"]
    await ensure_indexes(d, memory=True)
    await _intake(d)
    return d


async def test_hybrid_scenarios_label_everyone_and_reach_pool_size(intake_db, tmp_path):
    synth = tmp_path / "synthetic.json"
    synth.write_text(json.dumps({"scenarios": generate(seed=42, simulate_judgments=False)[:4]}), encoding="utf-8")
    scenarios, counts, warnings = await build_hybrid_scenarios(intake_db, pool_size=25, synthetic_paths=[synth])
    assert not warnings
    real_team = [s for s in scenarios if s["scenario_id"].startswith("HYB-REAL-")]
    from_synth = [s for s in scenarios if not s["scenario_id"].startswith("HYB-REAL-")]
    assert len(real_team) == 2 and len(from_synth) == 4
    for sc in scenarios:
        ids = [c["user_id"] for c in sc["candidates"]]
        assert len(ids) == len(set(ids))                                   # no id collisions
        assert set(sc["candidate_origin"]) == set(ids)
        # real people only ever appear under salted pseudonyms; nothing synthetic does
        assert all(cid.startswith("student-") == (o == "real") for cid, o in sc["candidate_origin"].items())
    for sc in real_team:
        assert len(sc["candidates"]) == 25 and set(sc["team_origin"].values()) == {"real"}
    for sc in from_synth:
        assert sum(o == "real" for o in sc["candidate_origin"].values()) == 12   # every consenting student
        assert set(sc["team_origin"].values()) == {"synthetic"}
    text = json.dumps(scenarios)
    assert "@" not in text                                                 # no e-mails
    assert "display_name" not in text and "Aarav (demo)" not in text       # no student names
    again, _, _ = await build_hybrid_scenarios(intake_db, pool_size=25, synthetic_paths=[synth])
    assert again == scenarios                                              # deterministic
    assert {c["scenario_id"] for c in counts} == {s["scenario_id"] for s in scenarios}


async def test_hybrid_scenarios_load_and_split_into_real_only(intake_db, tmp_path):
    scenarios, _, _ = await build_hybrid_scenarios(intake_db, pool_size=25)
    path = tmp_path / "hybrid.json"
    path.write_text(json.dumps({"scenarios": scenarios}), encoding="utf-8")
    loaded = load_scenarios([path])
    assert all(s.provenance == "hybrid" for s in loaded)
    subset = real_only(loaded)
    assert subset and all(all(s.origin(c.user_id) == "real" for c in s.candidates) for s in subset)
    check = origin_check(loaded, Evaluator(HashingEncoder()))
    assert check["scenarios"] == len(loaded) and check["difference_top5_minus_pool"]["mean"] is not None


def test_hybrid_scenario_must_label_everyone():
    sc = generate(seed=42, simulate_judgments=False)[0]
    sc = {**sc, "provenance": "hybrid", "team_origin": {m["user_id"]: "synthetic" for m in sc["team"]},
          "candidate_origin": {c["user_id"]: "synthetic" for c in sc["candidates"][1:]}}   # one missing
    with pytest.raises(ValueError, match="label every candidate"):
        scenario_from_dict(sc)


async def test_published_respondents_are_ranked_but_cannot_log_in_or_be_contacted(make_client, db):
    await _intake(db, n=6, teams=1)
    res = await publish_demo(db)
    visible = await db.intake_students.count_documents({"profile.visible": True})
    assert res["published"] == visible > 0
    assert (await publish_demo(db))["total_study_profiles"] == visible      # idempotent

    study = await db.users.find_one({"source": "intake"})
    anon = make_client()
    r = await anon.post("/api/v1/auth/login", {"email": study["email"], "password": "anything at all"})
    assert r.status_code == 401

    owner = await make_client().register("owner")
    await owner.put("/api/v1/profiles/me", profile({"React": 3}, primary_roles=["Frontend"]))
    p = (await owner.post("/api/v1/projects", project_payload())).json()
    rec = (await owner.get(f"/api/v1/projects/{p['id']}/recommendations", params={"limit": 100})).json()
    shown = [c for c in rec["candidates"] if c["profile"]["study_participant"]]
    assert shown and all("@" not in c["profile"]["display_name"] for c in shown)
    target = shown[0]["profile"]["user_id"]
    r = await owner.post(f"/api/v1/projects/{p['id']}/invitations", {"candidate_id": target})
    assert r.status_code == 409 and "study form" in r.json()["detail"]
    r = await owner.post("/api/v1/conversations", {"user_id": target})
    assert r.status_code == 409

    out = await store.withdraw(db, study["email"])
    assert out["demo_profile"] == 1
    assert await db.users.count_documents({"_id": study["_id"]}) == 0
    assert await db.profiles.count_documents({"_id": ObjectId(study["_id"])}) == 0
