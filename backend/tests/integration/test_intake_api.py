import pytest

STUDENT = {
    "email": "Asha@College.edu", "display_name": "Asha", "college": "IGDTUW",
    "consent": {"participate": True, "research_use": True},
    "profile": {"year": 3, "skills": [{"label": "nodejs", "proficiency": 3}], "declared_absent": ["Docker"],
                "availability": ["mon-eve"], "weekly_hours": 8, "work_mode": "online"},
}
TEAM = {
    "contact_email": "lead@college.edu", "college": "IGDTUW", "member_emails": ["mate@college.edu", "LEAD@college.edu"],
    "consent": {"participate": True, "research_use": True},
    "project": {"title": "Campus app", "description": "A campus app for events, clubs and notices.",
                "opportunity_type": "hackathon", "requirements": [{"skill": "React", "importance": 2, "desired_proficiency": 3}],
                "target_size": 4},
}


@pytest.fixture
def settings_overrides():
    return {"intake_enabled": True, "intake_rate_limit": 3, "mongodb_db": "assembl_pilot_test"}


async def test_student_and_team_submissions_are_stored_normalised(make_client, app_and_db):
    _, db = app_and_db
    c = make_client()
    assert (await c.get("/api/v1/intake/status")).json() == {"open": True}
    r = await c.post("/api/v1/intake/student", STUDENT)
    assert r.status_code == 201, r.text
    doc = await db.intake_students.find_one({"email": "asha@college.edu"})
    assert doc["source"] == "web_form" and doc["profile"]["skills"][0]["label"] == "Node.js"
    assert doc["profile"]["declared_absent"] == ["Docker"]
    r = await c.post("/api/v1/intake/team", TEAM)
    assert r.status_code == 201, r.text
    team = await db.intake_teams.find_one({})
    assert team["member_emails"] == ["mate@college.edu"]


async def test_consent_honeypot_full_team_and_rate_limit(make_client, app_and_db):
    _, db = app_and_db
    c = make_client()
    assert (await c.post("/api/v1/intake/student", {**STUDENT, "consent": {"participate": False}})).status_code == 422
    r = await c.post("/api/v1/intake/student", {**STUDENT, "website": "http://spam"})
    assert r.status_code == 201 and await db.intake_students.count_documents({}) == 0  # bot: silently dropped
    full = {**TEAM, "member_emails": ["a@c.edu", "b@c.edu", "c@c.edu"]}
    assert (await c.post("/api/v1/intake/team", full)).status_code == 422
    assert (await c.post("/api/v1/intake/student", STUDENT)).status_code == 429  # 4th request this hour


@pytest.mark.parametrize("settings_overrides", [{"intake_enabled": False}, {"intake_enabled": True, "mongodb_db": "assembl_demo"}])
async def test_form_closed_by_default_and_on_demo_db(make_client, settings_overrides):
    c = make_client()
    assert (await c.get("/api/v1/intake/status")).json() == {"open": False}
    assert (await c.post("/api/v1/intake/student", STUDENT)).status_code == 404
