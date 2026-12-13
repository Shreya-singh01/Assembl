"""C3 congestion-aware recommendations through the API."""

import pytest

from tests.integration.conftest import profile, project_payload


@pytest.fixture
def settings_overrides():
    return {"market_balancing": True, "market_capacity": 1, "market_per_slot": 1}


async def _market(make_client):
    owners, projects = [], []
    for i in range(3):
        o = await make_client().register(f"owner{i}")
        await o.put("/api/v1/profiles/me", profile({"React": 3}, primary_roles=["Frontend"]))
        projects.append((await o.post("/api/v1/projects", project_payload(title=f"Team project {i}", target_size=2))).json())
        owners.append(o)
    for handle, skills in [("star", {"Node.js": 4, "PostgreSQL": 3, "Machine Learning": 3}),
                           ("nodey", {"Node.js": 3}), ("pgdev", {"PostgreSQL": 2}), ("mlguy", {"Machine Learning": 3})]:
        c = await make_client().register(handle)
        await c.put("/api/v1/profiles/me", profile(skills, primary_roles=["Backend"]))
    return owners, projects


async def test_star_is_featured_to_at_most_capacity_teams(make_client):
    owners, projects = await _market(make_client)
    url = "/api/v1/projects/{}/recommendations"
    bal = [(await o.get(url.format(p["id"]))).json() for o, p in zip(owners, projects)]
    ind = [(await o.get(url.format(p["id"]), params={"mode": "independent"})).json() for o, p in zip(owners, projects)]
    assert all(r["mode"] == "balanced" for r in bal) and all(r["mode"] == "independent" for r in ind)
    assert all(r["candidates"][0]["profile"]["handle"] == "star" for r in ind)  # congestion without balancing
    featured = [[c["profile"]["handle"] for c in r["candidates"] if c["featured"]] for r in bal]
    assert all(len(f) == 1 for f in featured)                 # one open slot x L=1
    assert sum(f == ["star"] for f in featured) == 1          # q=1: star featured to one team only
    assert len({f[0] for f in featured}) == 3                 # every team gets a different suggestion
    for r in bal:
        assert r["candidates"][0]["featured"] and r["candidates"][0]["rank"] == 1
        star = next(c for c in r["candidates"] if c["profile"]["handle"] == "star")
        assert star["demand"] == 2                            # top-5 of the two *other* teams
        same = next(c for c in ind[bal.index(r)]["candidates"] if c["profile"]["handle"] == "star")
        assert star["score"] == same["score"] and star["explanation"] == same["explanation"]
        assert star["score_rank"] == 1


@pytest.mark.parametrize("settings_overrides", [{}])
async def test_balancing_off_by_default(make_client):
    owners, projects = await _market(make_client)
    r = (await owners[0].get(f"/api/v1/projects/{projects[0]['id']}/recommendations")).json()
    assert r["mode"] == "independent" and not any(c["featured"] for c in r["candidates"])
    assert all(c["demand"] is None for c in r["candidates"])


async def test_one_invalid_project_does_not_break_balancing(make_client, db):
    owners, projects = await _market(make_client)
    from bson import ObjectId
    # an inconsistent stored project (mandatory role rule, no vacant roles) is skipped, not fatal
    await db.projects.update_one({"_id": ObjectId(projects[2]["id"])}, {"$set": {"role_mandatory": True, "vacant_roles": []}})
    r = (await owners[0].get(f"/api/v1/projects/{projects[0]['id']}/recommendations")).json()
    assert r["mode"] == "balanced" and r["candidates"][0]["featured"]
