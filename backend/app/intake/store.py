"""Write intake records to MongoDB (collections `intake_students`, `intake_teams`).

* Normalisation uses the app's own functions (alias table, duplicate merging,
  requirement validation), so intake data matches what the app would store.
* One record per e-mail (students) or per (contact e-mail, title) (teams):
  the latest submission wins; earlier versions are kept in `history` (last 5).
* `withdraw` deletes everything a respondent submitted.
"""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import HTTPException

from app.services.auth import now
from app.services.profiles import normalize_input
from app.services.projects import _settings_from


async def save_student(db, rec: dict[str, Any]) -> dict[str, Any]:
    profile, notes = normalize_input(rec["profile_in"])
    doc = {"email": rec["email"], "display_name": rec["display_name"], "college": rec["college"],
           "consent": rec["consent"], "profile": profile, "normalization": notes, "import_notes": rec.get("import_notes", []), "source": rec["source"],
           "submitted_at": rec["submitted_at"], "updated_at": now()}
    prev = await db.intake_students.find_one({"email": rec["email"]})
    update: dict[str, Any] = {"$set": doc, "$setOnInsert": {"created_at": now()}}
    if prev:
        update["$push"] = {"history": {"$each": [{k: prev.get(k) for k in ("profile", "consent", "source", "updated_at")}],
                                       "$slice": -5}}
    await db.intake_students.update_one({"email": rec["email"]}, update, upsert=True)
    return {"email": rec["email"], "replaced": bool(prev), "normalization": notes}


async def save_team(db, rec: dict[str, Any]) -> dict[str, Any]:
    try:
        settings = _settings_from(rec["project_in"])
    except HTTPException as exc:            # e.g. duplicate skills after alias normalisation
        raise ValueError(str(exc.detail)) from None
    settings["creator_role"] = rec["project_in"].creator_role
    key = {"contact_email": rec["contact_email"], "title_key": settings["title"].strip().lower()}
    doc = {**key, "member_emails": rec["member_emails"], "college": rec["college"], "consent": rec["consent"],
           "project": settings, "import_notes": rec.get("import_notes", []), "source": rec["source"], "submitted_at": rec["submitted_at"], "updated_at": now()}
    prev = await db.intake_teams.find_one(key)
    update: dict[str, Any] = {"$set": doc, "$setOnInsert": {"created_at": now()}}
    if prev:
        update["$push"] = {"history": {"$each": [{k: prev.get(k) for k in ("project", "member_emails", "updated_at")}],
                                       "$slice": -5}}
    await db.intake_teams.update_one(key, update, upsert=True)
    return {"contact_email": rec["contact_email"], "title": settings["title"], "replaced": bool(prev)}


async def withdraw(db, email: str) -> dict[str, int]:
    from .demo import unpublish

    email = email.strip().lower()
    return {
        "demo_profile": await unpublish(db, email),
        "students": (await db.intake_students.delete_many({"email": email})).deleted_count,
        "teams": (await db.intake_teams.delete_many({"contact_email": email})).deleted_count,
        "removed_from_teams": (await db.intake_teams.update_many({"member_emails": email},
                                                                 {"$pull": {"member_emails": email}})).modified_count,
    }


def _college_groups(names) -> dict[str, list[str]]:
    from .scenarios import college_key

    groups: dict[str, list[str]] = {}
    for n in sorted(x for x in names if x):
        groups.setdefault(college_key(n), []).append(n)
    return groups


async def summary(db) -> dict[str, Any]:
    return {
        "students": await db.intake_students.count_documents({}),
        "students_research_consent": await db.intake_students.count_documents({"consent.research_use": True}),
        "students_without_skills": await db.intake_students.count_documents({"profile.skills": {"$size": 0}}),
        "students_availability_not_stated": await db.intake_students.count_documents({"profile.availability": None}),
        "teams": await db.intake_teams.count_documents({}),
        "teams_research_consent": await db.intake_teams.count_documents({"consent.research_use": True}),
        "colleges": sorted(c for c in await db.intake_students.distinct("college") if c),
        "college_groups": _college_groups(await db.intake_students.distinct("college")),
        "sources": {s: await db.intake_students.count_documents({"source": s})
                    for s in await db.intake_students.distinct("source")},
    }


async def pseudonym_salt(db) -> str:
    """A random salt kept in the database, so pseudonymous ids are stable across
    exports but cannot be reversed by hashing guessed e-mail addresses."""
    doc = await db.intake_meta.find_one({"_id": "pseudonym_salt"})
    if doc:
        return doc["value"]
    value = secrets.token_hex(16)
    await db.intake_meta.update_one({"_id": "pseudonym_salt"}, {"$setOnInsert": {"value": value}}, upsert=True)
    return (await db.intake_meta.find_one({"_id": "pseudonym_salt"}))["value"]
