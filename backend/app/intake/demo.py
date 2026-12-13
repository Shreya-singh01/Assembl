"""Show consenting real study respondents as profiles in a demo database.

Only students who agreed to take part AND answered "Show my profile to teams"
= Yes are published. Each becomes a user without a password (`source:
"intake"`): they cannot log in, cannot be invited or messaged (the API returns
409), but are ranked in recommendations like anyone else and carry a
"study participant" badge. Their e-mail is stored (it identifies them for
withdrawal) but never shown; the display name is the one they gave.

Never run against `assembl_demo` (purely synthetic); the CLI refuses it.
"""

from __future__ import annotations

import hashlib
from typing import Any

from app.schemas.profiles import ProfileIn
from app.services.auth import now
from app.services.profiles import save_profile

_PROFILE_FIELDS = ("year", "branch", "declared_absent", "primary_roles", "secondary_roles", "interests",
                   "availability", "weekly_hours", "work_mode")


def _profile_in(stored: dict[str, Any]) -> ProfileIn:
    """Rebuild the API input from the stored (already normalised) intake profile."""
    data = {k: stored.get(k) for k in _PROFILE_FIELDS if stored.get(k) is not None}
    data["skills"] = [{"label": s["label"], "proficiency": s["proficiency"], "kind": s.get("kind", "technical")}
                      for s in stored.get("skills", [])]
    data["projects"] = [{k: p[k] for k in ("title", "summary", "contribution", "link") if p.get(k)}
                        for p in stored.get("projects", []) if p.get("title")]
    data["visible"] = True
    return ProfileIn(**data)


def _handle(email: str) -> str:
    return "study-" + hashlib.sha256(email.encode()).hexdigest()[:8]


async def publish_demo(db, encoder=None) -> dict[str, int]:
    published = skipped = 0
    async for st in db.intake_students.find({"consent.participate": True}).sort("email", 1):
        if not st["profile"].get("visible"):
            skipped += 1
            continue
        email = st["email"]
        existing = await db.users.find_one({"email": email})
        if existing and existing.get("source") != "intake":
            skipped += 1        # a real app account with this e-mail exists: never overwrite it
            continue
        handle = _handle(email)
        user = {"email": email, "password_hash": None, "source": "intake",
                "display_name": (st.get("display_name") or "Study participant")[:60],
                "handle": handle, "handle_key": handle, "role": "student",
                "consent": {"terms_accepted_at": None, "research_participation": bool(st["consent"].get("research_use"))}}
        await db.users.update_one({"email": email}, {"$set": user, "$setOnInsert": {"created_at": now()}}, upsert=True)
        uid = (await db.users.find_one({"email": email}, {"_id": 1}))["_id"]
        await save_profile(db, uid, _profile_in(st["profile"]))
        published += 1
    if encoder is not None and published:
        from app.services.embedding_store import EmbeddingStore

        ids = [u["_id"] async for u in db.users.find({"source": "intake"}, {"_id": 1})]
        docs = [d async for d in db.profiles.find({"_id": {"$in": ids}})]
        await EmbeddingStore(db, encoder).profile_vectors(docs)
    return {"published": published, "skipped": skipped,
            "total_study_profiles": await db.users.count_documents({"source": "intake"})}


async def unpublish(db, email: str) -> int:
    """Remove a published respondent everywhere (used by `withdraw`)."""
    user = await db.users.find_one({"email": email, "source": "intake"}, {"_id": 1})
    if not user:
        return 0
    uid = user["_id"]
    await db.profiles.delete_one({"_id": uid})
    await db.embeddings.delete_many({"user_id": uid})
    await db.invitations.delete_many({"candidate_id": uid})
    await db.impressions.delete_many({"candidate_id": str(uid)})
    await db.users.delete_one({"_id": uid})
    return 1
