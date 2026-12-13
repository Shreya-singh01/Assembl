import pytest
from mongomock_motor import AsyncMongoMockClient

from app.db.mongo import ensure_indexes
from app.intake import store
from app.intake.google_form import parse_csv
from app.intake.sample import student_csv, team_csv
from app.intake.scenarios import build_real_scenarios
from app.research.scenario import scenario_from_dict


@pytest.fixture
async def db():
    d = AsyncMongoMockClient(tz_aware=True)["intake_test"]
    await ensure_indexes(d, memory=True)
    return d


async def _load(db, n=20, teams=4):
    for r in parse_csv(student_csv(n), "student"):
        await store.save_student(db, r.record)
    for r in parse_csv(team_csv(n, teams), "team"):
        await store.save_team(db, r.record)


async def test_store_normalises_and_deduplicates(db):
    await _load(db)
    await _load(db)  # a second submission replaces the first and keeps history
    s = await store.summary(db)
    assert s["students"] == 20 and s["teams"] == 4
    doc = await db.intake_students.find_one({})
    assert len(doc["history"]) == 1
    labels = [sk["label"] for d in [x async for x in db.intake_students.find({})] for sk in d["profile"]["skills"]]
    assert "nodejs" not in labels and "postgres" not in labels  # alias table applied


async def test_real_scenarios_are_pseudonymous_and_valid(db):
    await _load(db)
    scenarios, warnings = await build_real_scenarios(db)
    assert len(scenarios) == 4 and not warnings
    text = str(scenarios)
    assert "@" not in text  # no e-mails
    assert "Aarav (demo)" not in text and "display_name" not in text  # no student names
    for sc in scenarios:
        s = scenario_from_dict(sc)
        assert s.provenance == "real" and len(s.team) == 2 and len(s.candidates) == 18
        assert not {m.user_id for m in s.team} & {c.user_id for c in s.candidates}
    again, _ = await build_real_scenarios(db)
    assert [s["scenario_id"] for s in again] == [s["scenario_id"] for s in scenarios]  # stable ids


async def test_withdraw_removes_everything(db):
    await _load(db)
    first = (await db.intake_teams.find_one({}))
    mate = first["member_emails"][0]
    res = await store.withdraw(db, mate)
    assert res["students"] == 1 and res["removed_from_teams"] == 1
    assert await db.intake_students.count_documents({"email": mate}) == 0


async def test_research_consent_is_respected(db):
    await _load(db)
    await db.intake_students.update_many({}, {"$set": {"consent.research_use": False}})
    scenarios, warnings = await build_real_scenarios(db)
    assert scenarios == [] and warnings
