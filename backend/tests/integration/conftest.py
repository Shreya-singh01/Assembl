"""API test harness: in-memory MongoDB + deterministic hashing encoder.

Never points at a real database.
"""

from __future__ import annotations

import itertools
import os
import uuid

import httpx
import pytest
from mongomock_motor import AsyncMongoMockClient

from app.core.config import Settings
from app.db.mongo import ensure_indexes
from app.main import create_app
from app.services.embeddings import HashingEncoder

_counter = itertools.count()


REAL_MONGO = os.environ.get("ASSEMBL_TEST_MONGODB_URL")


@pytest.fixture(autouse=True)
def test_admin(monkeypatch):
    """Tests use admin@example.edu as an administrator in addition to the real list."""
    from app.core import admins

    monkeypatch.setattr(admins, "ADMIN_EMAILS", admins.ADMIN_EMAILS | {"admin@example.edu"})
    # never send real e-mail from tests, whatever backend/.env says (environment variables beat .env)
    for key, value in {"EMAIL_BACKEND": "console", "RESEND_API_KEY": "", "BREVO_API_KEY": ""}.items():
        monkeypatch.setenv(key, value)


@pytest.fixture
def settings_overrides() -> dict:
    """Override in a test module to change app settings (e.g. enable the experiment)."""
    return {}


@pytest.fixture
async def app_and_db(settings_overrides):
    # Default: in-memory mock. Set ASSEMBL_TEST_MONGODB_URL to run the same tests
    # against a real MongoDB; each test gets a throwaway database that is dropped.
    if REAL_MONGO:
        from motor.motor_asyncio import AsyncIOMotorClient

        client = AsyncIOMotorClient(REAL_MONGO, tz_aware=True, serverSelectionTimeoutMS=10000)
        db = client[f"assembl_test_{uuid.uuid4().hex[:10]}"]
        await ensure_indexes(db, memory=False)
    else:
        client = AsyncMongoMockClient(tz_aware=True)
        db = client[f"test_{next(_counter)}"]
        await ensure_indexes(db, memory=True)
    settings = Settings(environment="test", mongodb_url="memory://", embedding_backend="hashing",
                        cors_origins="http://localhost:5173",
                        login_rate_limit=5, message_rate_limit=5, **settings_overrides)
    asgi = create_app(settings, encoder=HashingEncoder(), db=db)
    api = asgi.fastapi
    try:
        async with api.router.lifespan_context(api):
            yield asgi, db
    finally:
        if REAL_MONGO:
            await client.drop_database(db.name)
            client.close()


class Api:
    """Thin client wrapper that remembers the CSRF token like the frontend does."""

    def __init__(self, client: httpx.AsyncClient, mailer=None):
        self.c = client
        self.mailer = mailer
        self.csrf: str | None = None
        self.user: dict | None = None

    def _h(self, extra=None):
        h = {"X-CSRF-Token": self.csrf} if self.csrf else {}
        return {**h, **(extra or {})}

    async def get(self, url, **kw):
        return await self.c.get(url, headers=self._h(kw.pop("headers", None)), **kw)

    async def post(self, url, json=None, **kw):
        return await self.c.post(url, json=json, headers=self._h(kw.pop("headers", None)), **kw)

    async def put(self, url, json=None, **kw):
        return await self.c.put(url, json=json, headers=self._h(kw.pop("headers", None)), **kw)

    async def delete(self, url, **kw):
        return await self.c.delete(url, headers=self._h(kw.pop("headers", None)), **kw)

    async def register(self, name: str, email: str | None = None, *, verify: bool = True):
        """Create an account; by default also click the verification link from the (console) outbox."""
        email = email or f"{name}@example.edu"
        r = await self.post("/api/v1/auth/register", {
            "email": email, "password": "correct horse battery", "display_name": name.title(),
            "handle": name, "accept_terms": True})
        assert r.status_code == 201, r.text
        self.csrf, self.user = r.json()["csrf_token"], r.json()["user"]
        if verify:
            r = await self.post("/api/v1/auth/verify-email", {"token": token_from(self.mailer, email, "verify")})
            assert r.status_code == 204, r.text
            self.user = (await self.get("/api/v1/auth/me")).json()["user"]
        return self


def token_from(mailer, to: str, kind: str) -> str:
    """Token in the newest e-mail of this kind sent to this address (console backend)."""
    mail = next(m for m in reversed(mailer.outbox) if m.to == to.lower() and m.kind == kind)
    return mail.link.split("#token=", 1)[1]


@pytest.fixture
def make_client(app_and_db):
    asgi, _ = app_and_db
    clients: list[httpx.AsyncClient] = []

    def make() -> Api:
        c = httpx.AsyncClient(transport=httpx.ASGITransport(app=asgi), base_url="http://testserver")
        clients.append(c)
        return Api(c, asgi.fastapi.state.mailer)

    yield make


@pytest.fixture
def mailer(app_and_db):
    return app_and_db[0].fastapi.state.mailer


@pytest.fixture
def db(app_and_db):
    return app_and_db[1]


def profile(skills: dict[str, int], **kw) -> dict:
    base = {"year": 2, "branch": "CSE", "skills": [{"label": k, "proficiency": v} for k, v in skills.items()],
            "primary_roles": [], "interests": [], "availability": None, "visible": True}
    base.update(kw)
    return base


def project_payload(**kw) -> dict:
    base = {
        "title": "Placement prep platform",
        "description": "A placement-preparation web application with mock interviews and analytics.",
        "opportunity_type": "hackathon",
        "requirements": [
            {"skill": "React", "importance": 2, "desired_proficiency": 3},
            {"skill": "Machine Learning", "importance": 2, "desired_proficiency": 3},
            {"skill": "nodejs", "importance": 3, "desired_proficiency": 3},
            {"skill": "postgres", "importance": 3, "desired_proficiency": 2},
        ],
        "target_size": 4,
        "creator_role": "Frontend",
        "vacant_roles": ["Backend", "ML"],
    }
    base.update(kw)
    return base
