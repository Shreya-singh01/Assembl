"""C1 field-experiment instrumentation and C2 joint set suggestions, through the API."""

import pytest
from bson import ObjectId

from app.services.experiment import arm_for
from tests.integration.conftest import profile, project_payload


@pytest.fixture
def settings_overrides():
    return {"experiment_enabled": True, "mongodb_db": "assembl_pilot", "experiment_db": "assembl_pilot"}


async def _team_with_candidates(make_client, title="Placement prep platform"):
    owner = await make_client().register("owner")
    await owner.put("/api/v1/profiles/me", profile({"React": 3}, primary_roles=["Frontend"]))
    p = (await owner.post("/api/v1/projects", project_payload(title=title, target_size=4))).json()
    cands = {}
    for handle, skills, role in [("nodey", {"Node.js": 3}, "Backend"), ("nodez", {"Node.js": 3}, "Backend"),
                                 ("pgdev", {"PostgreSQL": 2}, "Backend"), ("mlguy", {"Machine Learning": 3}, "ML")]:
        c = await make_client().register(handle)
        await c.put("/api/v1/profiles/me", profile(skills, primary_roles=[role]))
        cands[handle] = c
    return owner, p, cands


async def _project_in_arm(make_client, arm: str):
    """Create projects until one lands in the requested arm (assignment is a hash of the id)."""
    owner, p, cands = await _team_with_candidates(make_client)
    for i in range(20):
        if arm_for(p["id"], True) == arm:
            return owner, p, cands
        p = (await owner.post("/api/v1/projects", project_payload(title=f"Another project {i}", target_size=4))).json()
    raise AssertionError("no project landed in the requested arm")


def test_arm_assignment_is_deterministic_and_balanced():
    ids = [str(ObjectId()) for _ in range(400)]
    arms = [arm_for(i, True) for i in ids]
    assert arms == [arm_for(i, True) for i in ids]
    assert 150 < arms.count("explained") < 250
    assert all(arm_for(i, False) == "explained" for i in ids)


async def test_explained_arm_logs_impressions_and_snapshots_invitations(make_client, db):
    owner, p, cands = await _project_in_arm(make_client, "explained")
    rec = (await owner.get(f"/api/v1/projects/{p['id']}/recommendations")).json()
    assert rec["arm"] == "explained" and rec["candidates"][0]["explanation"] is not None
    pid = ObjectId(p["id"])
    imps = [i async for i in db.impressions.find({"project_id": pid})]
    assert len(imps) == len(rec["candidates"]) and {i["arm"] for i in imps} == {"explained"}
    assert all("added_coverage" in i and "sim_to_team" in i and "net_dist" in i for i in imps)

    target = rec["candidates"][0]["profile"]["user_id"]
    await owner.post(f"/api/v1/projects/{p['id']}/invitations", {"candidate_id": target})
    inv = await db.invitations.find_one({"project_id": pid, "candidate_id": ObjectId(target)})
    assert inv["context"]["arm"] == "explained" and inv["context"]["rank"] == 1
    assert inv["context"]["added_coverage"] == pytest.approx(rec["candidates"][0]["added_coverage"])
    assert "net_dist" in inv["context"]


async def test_ranked_only_arm_hides_explanations_but_keeps_order(make_client, db):
    owner, p, _ = await _project_in_arm(make_client, "ranked_only")
    rec = (await owner.get(f"/api/v1/projects/{p['id']}/recommendations")).json()
    assert rec["arm"] == "ranked_only" and rec["team_coverage"] is None
    for c in rec["candidates"]:
        assert c["explanation"] is None and c["score"] is None and c["features"] is None
        assert c["featured"] is None and c["demand"] is None and c["score_rank"] is None
    imps = sorted([i async for i in db.impressions.find({"project_id": ObjectId(p["id"])})], key=lambda i: i["rank"])
    assert [i["candidate_id"] for i in imps] == [c["profile"]["user_id"] for c in rec["candidates"]]
    assert all(i["added_coverage"] is not None for i in imps)  # logged server-side even when hidden
    s = (await owner.get(f"/api/v1/projects/{p['id']}/recommendations/set", params={"k": 2})).json()
    assert s == {"arm": "ranked_only", "available": False}


async def test_set_suggestion_avoids_duplicate_gap_fillers(make_client):
    owner, p, _ = await _project_in_arm(make_client, "explained")
    s = (await owner.get(f"/api/v1/projects/{p['id']}/recommendations/set", params={"k": 2})).json()
    assert s["available"] and s["k"] == 2
    handles = {m["profile"]["handle"] for m in s["members"]}
    assert not {"nodey", "nodez"} <= handles  # never both Node.js-only candidates
    assert s["coverage_after"] >= s["independent_top_k"]["coverage_after"]
    assert s["redundant"] == []
    assert all(m["covers"] for m in s["members"])


async def test_set_endpoint_is_owner_only(make_client):
    owner, p, cands = await _team_with_candidates(make_client)
    r = await cands["nodey"].get(f"/api/v1/projects/{p['id']}/recommendations/set")
    assert r.status_code == 403
