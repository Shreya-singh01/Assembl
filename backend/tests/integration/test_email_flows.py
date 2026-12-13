"""E-mail verification, password reset/change and claiming a study-form profile."""

from __future__ import annotations

from datetime import timedelta

from bson import ObjectId

from app.core.security import token_digest
from app.services.auth import now
from tests.integration.conftest import profile, token_from

PW = "correct horse battery"


async def test_register_sends_verification_and_link_verifies(make_client, mailer, db):
    a = await make_client().register("asha", verify=False)
    assert a.user["email_verified"] is False
    mail = mailer.outbox[-1]
    assert mail.to == "asha@example.edu" and mail.kind == "verify" and "/verify-email#token=" in mail.link
    token = token_from(mailer, "asha@example.edu", "verify")
    # only the digest is stored
    assert await db.email_tokens.find_one({"_id": token_digest(token)})
    assert await db.email_tokens.count_documents({"_id": token}) == 0
    anon = make_client()
    assert (await anon.post("/api/v1/auth/verify-email", {"token": token})).status_code == 204
    assert (await a.get("/api/v1/auth/me")).json()["user"]["email_verified"] is True
    # single use
    assert (await anon.post("/api/v1/auth/verify-email", {"token": token})).status_code == 400
    assert (await anon.post("/api/v1/auth/verify-email", {"token": "x" * 43})).status_code == 400


async def test_resend_verification_replaces_old_link(make_client, mailer):
    a = await make_client().register("asha", verify=False)
    old = token_from(mailer, "asha@example.edu", "verify")
    assert (await a.post("/api/v1/auth/resend-verification")).status_code == 204
    new = token_from(mailer, "asha@example.edu", "verify")
    assert new != old
    assert (await a.post("/api/v1/auth/verify-email", {"token": old})).status_code == 400
    assert (await a.post("/api/v1/auth/verify-email", {"token": new})).status_code == 204
    n = len(mailer.outbox)
    assert (await a.post("/api/v1/auth/resend-verification")).status_code == 204  # already verified: no mail
    assert len(mailer.outbox) == n


async def test_admin_requires_verified_email(make_client, mailer):
    a = await make_client().register("admin", email="admin@example.edu", verify=False)
    assert a.user["role"] == "student"
    assert (await a.get("/api/v1/research/status")).status_code in (200, 403)
    assert (await a.post("/api/v1/research/scenarios/synthetic")).status_code == 403
    await a.post("/api/v1/auth/verify-email", {"token": token_from(mailer, "admin@example.edu", "verify")})
    assert (await a.get("/api/v1/auth/me")).json()["user"]["role"] == "admin"


async def test_forgot_and_reset_password(make_client, mailer, db):
    a = await make_client().register("asha")
    anon = make_client()
    n = len(mailer.outbox)
    # unknown address: same answer, nothing sent
    r = await anon.post("/api/v1/auth/password/forgot", {"email": "nobody@example.edu"})
    assert r.status_code == 202 and len(mailer.outbox) == n
    r2 = await anon.post("/api/v1/auth/password/forgot", {"email": "ASHA@example.edu"})
    assert r2.status_code == 202 and r2.json() == r.json()
    token = token_from(mailer, "asha@example.edu", "reset")
    assert "/reset-password#token=" in mailer.outbox[-1].link

    assert (await anon.post("/api/v1/auth/password/reset", {"token": token, "new_password": "short"})).status_code == 422
    r = await anon.post("/api/v1/auth/password/reset", {"token": token, "new_password": "a brand new passphrase"})
    assert r.status_code == 204
    assert mailer.outbox[-1].kind == "changed"
    # every session signed out; old password rejected, new one works; link used up
    assert (await a.get("/api/v1/auth/me")).status_code == 401
    assert (await anon.post("/api/v1/auth/login", {"email": "asha@example.edu", "password": PW})).status_code == 401
    assert (await anon.post("/api/v1/auth/login", {"email": "asha@example.edu",
                                                   "password": "a brand new passphrase"})).status_code == 200
    r = await anon.post("/api/v1/auth/password/reset", {"token": token, "new_password": "another new passphrase"})
    assert r.status_code == 400


async def test_reset_token_expires_and_is_purpose_bound(make_client, mailer, db):
    await make_client().register("asha", verify=False)
    anon = make_client()
    verify_token = token_from(mailer, "asha@example.edu", "verify")
    # a verification token cannot reset a password
    r = await anon.post("/api/v1/auth/password/reset", {"token": verify_token, "new_password": "a brand new passphrase"})
    assert r.status_code == 400
    await anon.post("/api/v1/auth/password/forgot", {"email": "asha@example.edu"})
    token = token_from(mailer, "asha@example.edu", "reset")
    await db.email_tokens.update_one({"_id": token_digest(token)}, {"$set": {"expires_at": now() - timedelta(seconds=1)}})
    r = await anon.post("/api/v1/auth/password/reset", {"token": token, "new_password": "a brand new passphrase"})
    assert r.status_code == 400


async def test_forgot_password_mail_is_rate_limited_per_address(make_client, mailer):
    await make_client().register("asha")
    anon = make_client()
    for _ in range(5):
        assert (await anon.post("/api/v1/auth/password/forgot", {"email": "asha@example.edu"})).status_code == 202
    assert sum(1 for m in mailer.outbox if m.kind == "reset") == 3


async def test_change_password(make_client, mailer):
    a = await make_client().register("asha")
    other = await make_client().post("/api/v1/auth/login", {"email": "asha@example.edu", "password": PW})
    assert other.status_code == 200
    r = await a.post("/api/v1/auth/password/change", {"current_password": "wrong password!", "new_password": "x" * 12})
    assert r.status_code == 401
    r = await a.post("/api/v1/auth/password/change", {"current_password": PW, "new_password": PW})
    assert r.status_code == 422
    r = await a.post("/api/v1/auth/password/change", {"current_password": PW, "new_password": "a brand new passphrase"})
    assert r.status_code == 200
    a.csrf = r.json()["csrf_token"]
    # this browser stays signed in with a fresh session; the CSRF token is new
    assert (await a.get("/api/v1/auth/me")).status_code == 200
    assert (await a.put("/api/v1/auth/me", {"display_name": "Asha K"})).status_code == 200
    assert mailer.outbox[-1].kind == "changed"
    anon = make_client()
    assert (await anon.post("/api/v1/auth/login", {"email": "asha@example.edu", "password": PW})).status_code == 401


async def test_change_password_requires_csrf(make_client):
    a = await make_client().register("asha")
    a.csrf = None
    r = await a.post("/api/v1/auth/password/change", {"current_password": PW, "new_password": "a brand new passphrase"})
    assert r.status_code == 403


# -- claiming a study profile -------------------------------------------------------------

async def _study_user(db, email="ria@college.edu") -> ObjectId:
    """A respondent published by `python -m app.intake publish-demo` (no password)."""
    res = await db.users.insert_one({
        "email": email, "password_hash": None, "source": "intake", "display_name": "Ria",
        "handle": "study-1a2b3c4d", "handle_key": "study-1a2b3c4d", "role": "student", "created_at": now(),
        "consent": {"terms_accepted_at": None, "research_participation": True}})
    return res.inserted_id


async def test_claim_study_profile(make_client, mailer, db):
    uid = await _study_user(db)
    owner = await make_client().register("owner")
    await owner.put("/api/v1/profiles/me", profile({"React": 3}))
    anon = make_client()
    # cannot log in yet
    assert (await anon.post("/api/v1/auth/login", {"email": "ria@college.edu", "password": PW})).status_code == 401
    n = len(mailer.outbox)
    assert (await anon.post("/api/v1/auth/claim/start", {"email": "nobody@x.edu"})).status_code == 202
    assert (await anon.post("/api/v1/auth/claim/start", {"email": "owner@example.edu"})).status_code == 202  # has a login
    assert len(mailer.outbox) == n
    assert (await anon.post("/api/v1/auth/claim/start", {"email": "ria@college.edu"})).status_code == 202
    token = token_from(mailer, "ria@college.edu", "claim")
    assert "/claim#token=" in mailer.outbox[-1].link

    info = (await anon.post("/api/v1/auth/claim/info", {"token": token})).json()
    assert info == {"display_name": "Ria", "handle": "study-1a2b3c4d", "email_hint": "ri*@college.edu"}
    # handle clash leaves the link usable
    r = await anon.post("/api/v1/auth/claim/complete", {"token": token, "password": PW, "handle": "owner",
                                                          "accept_terms": True})
    assert r.status_code == 409
    r = await anon.post("/api/v1/auth/claim/complete", {"token": token, "password": PW, "handle": "ria_k",
                                                          "accept_terms": True})
    assert r.status_code == 200, r.text
    me = r.json()["user"]
    assert me["handle"] == "ria_k" and me["email_verified"] is True and me["id"] == str(uid)
    anon.csrf = r.json()["csrf_token"]
    assert (await anon.get("/api/v1/auth/me")).status_code == 200

    doc = await db.users.find_one({"_id": uid})
    assert doc["source"] == "intake_claimed" and doc["password_hash"] and doc["consent"]["terms_accepted_at"]
    # the link is used up, and the profile can now be invited / messaged like anyone else
    assert (await make_client().post("/api/v1/auth/claim/info", {"token": token})).status_code == 400
    assert (await anon.put("/api/v1/profiles/me", profile({"Python": 3}))).status_code == 200
    r = await owner.post("/api/v1/conversations", {"user_id": str(uid)})
    assert r.status_code in (200, 201), r.text
    assert (await owner.get(f"/api/v1/profiles/{uid}")).json()["study_participant"] is False
    login = await make_client().post("/api/v1/auth/login", {"email": "ria@college.edu", "password": PW})
    assert login.status_code == 200


async def test_register_with_study_email_sends_claim(make_client, mailer, db):
    await _study_user(db)
    r = await make_client().post("/api/v1/auth/register", {
        "email": "Ria@College.edu", "password": PW, "display_name": "Ria", "handle": "ria", "accept_terms": True})
    assert r.status_code == 409 and "claim" in r.json()["detail"]
    assert mailer.outbox[-1].kind == "claim" and mailer.outbox[-1].to == "ria@college.edu"
    assert await db.users.count_documents({"email": "ria@college.edu"}) == 1


async def test_forgot_password_for_study_profile_sends_claim(make_client, mailer, db):
    await _study_user(db)
    assert (await make_client().post("/api/v1/auth/password/forgot", {"email": "ria@college.edu"})).status_code == 202
    assert mailer.outbox[-1].kind == "claim"


async def test_claim_requires_terms(make_client, mailer, db):
    await _study_user(db)
    anon = make_client()
    await anon.post("/api/v1/auth/claim/start", {"email": "ria@college.edu"})
    token = token_from(mailer, "ria@college.edu", "claim")
    r = await anon.post("/api/v1/auth/claim/complete", {"token": token, "password": PW, "accept_terms": False})
    assert r.status_code == 422
    r = await anon.post("/api/v1/auth/claim/complete", {"token": token, "password": PW, "accept_terms": True})
    assert r.status_code == 200 and r.json()["user"]["handle"] == "study-1a2b3c4d"


async def test_delete_account_removes_tokens(make_client, db):
    a = await make_client().register("asha", verify=False)
    uid = ObjectId(a.user["id"])
    assert await db.email_tokens.count_documents({"user_id": uid}) == 1
    assert (await a.post("/api/v1/auth/delete-account", {"password": PW, "confirm": "DELETE"})).status_code == 204
    assert await db.email_tokens.count_documents({"user_id": uid}) == 0


def test_production_requires_email_backend():
    from app.core.config import Settings

    base = dict(environment="production", cookie_secure=True, mongodb_url="mongodb+srv://x")
    problems = Settings(**base).check_production()
    assert any("EMAIL_BACKEND" in p for p in problems) and any("APP_BASE_URL" in p for p in problems)
    ok = Settings(**base, email_backend="resend", resend_api_key="re_x", app_base_url="https://assembl.example")
    assert ok.check_production() == []


def test_brevo_request_shape():
    from app.core.config import Settings
    from app.services.mailer import BREVO_URL, Email, Mailer

    m = Mailer(Settings(email_backend="brevo", brevo_api_key="k", email_from="Assembl <assembl.app@gmail.com>"))
    url, payload, headers = m._request(Email(to="a@x.edu", subject="S", text="t", html="<p>t</p>"))
    assert url == BREVO_URL and headers["api-key"] == "k"
    assert payload["sender"] == {"name": "Assembl", "email": "assembl.app@gmail.com"}
    assert payload["to"] == [{"email": "a@x.edu"}] and payload["htmlContent"] == "<p>t</p>"
    prod = dict(environment="production", cookie_secure=True, mongodb_url="mongodb+srv://x", app_base_url="https://a.app")
    assert Settings(**prod, email_backend="brevo", brevo_api_key="k").check_production() == []
    assert Settings(**prod, email_backend="brevo").check_production()
