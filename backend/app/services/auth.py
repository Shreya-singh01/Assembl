"""Accounts and server-side sessions."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from pymongo.errors import DuplicateKeyError

from app.core.admins import DEMO_DOMAIN_SUFFIX, role_for
from app.core.config import Settings
from app.core.errors import conflict
from app.core.security import DUMMY_HASH, hash_password, new_token, token_digest, verify_password


def now() -> datetime:
    return datetime.now(timezone.utc)


class UnclaimedProfile(Exception):
    """Registration hit an e-mail that already has a study-form profile without a login."""

    def __init__(self, user: dict):
        super().__init__("unclaimed study profile")
        self.user = user


NO_LOGIN_DEMO = "This is a demo profile (synthetic data), so it can't be contacted"
NO_LOGIN_STUDY = "This student joined through the study form and has no account yet, so they can't be contacted"


def no_login_reason(user: dict) -> str | None:
    """Why a user can't be invited, messaged or asked to join (they cannot sign in to answer), or None."""
    if user.get("password_hash"):
        return None
    return NO_LOGIN_STUDY if user.get("source") == "intake" else NO_LOGIN_DEMO


def is_unclaimed(user: dict) -> bool:
    """A profile published from the study form whose owner has not set a password yet."""
    return user.get("source") == "intake" and not user.get("password_hash")


async def register(db, settings: Settings, email: str, password: str, display_name: str, handle: str) -> dict:
    email = email.strip().lower()
    doc = {
        "email": email,
        "password_hash": hash_password(password),
        "display_name": display_name,
        "handle": handle,
        "handle_key": handle.lower(),
        "role": "student",  # admin only after the e-mail is verified (see sync_role)
        "email_verified": False,
        "created_at": now(),
        "consent": {"terms_accepted_at": now(), "research_participation": False},
    }
    existing = await db.users.find_one({"$or": [{"email": email}, {"handle_key": doc["handle_key"]}]},
                                       {"_id": 1, "email": 1, "source": 1, "password_hash": 1})
    if existing and existing["email"] == email and is_unclaimed(existing):
        raise UnclaimedProfile(existing)
    if existing:
        raise conflict("An account with that e-mail or handle already exists")
    try:
        res = await db.users.insert_one(doc)
    except DuplicateKeyError:
        raise conflict("An account with that e-mail or handle already exists") from None
    doc["_id"] = res.inserted_id
    return doc


async def authenticate(db, email: str, password: str) -> dict | None:
    user = await db.users.find_one({"email": email.strip().lower()})
    if not user or not user.get("password_hash"):  # no account, or a study-form profile without a login
        verify_password(password, DUMMY_HASH)  # equalise timing
        return None
    if not verify_password(password, user["password_hash"]):
        return None
    return await sync_role(db, user)


async def sync_role(db, user: dict) -> dict:
    """Apply the admin list in app/core/admins.py to an existing account."""
    role = role_for(user["email"], user.get("role", "student"), email_verified=bool(user.get("email_verified")))
    if role != user.get("role"):
        await db.users.update_one({"_id": user["_id"]}, {"$set": {"role": role}})
        user = {**user, "role": role}
    return user


async def create_session(db, settings: Settings, user_id) -> tuple[str, dict]:
    token = new_token()
    session = {
        "_id": token_digest(token),
        "user_id": user_id,
        "csrf_token": new_token(),
        "created_at": now(),
        "last_seen": now(),
        "expires_at": now() + timedelta(hours=settings.session_ttl_hours),
    }
    await db.sessions.insert_one(session)
    return token, session


async def session_user(db, token: str | None) -> tuple[dict, dict] | None:
    if not token or len(token) > 128:
        return None
    session = await db.sessions.find_one({"_id": token_digest(token)})
    if not session:
        return None
    expires = session["expires_at"]
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires <= now():
        await db.sessions.delete_one({"_id": session["_id"]})
        return None
    user = await db.users.find_one({"_id": session["user_id"]})
    if not user:
        return None
    return session, user


async def destroy_session(db, token: str | None) -> None:
    if token:
        await db.sessions.delete_one({"_id": token_digest(token)})


async def destroy_all_sessions(db, user_id) -> None:
    await db.sessions.delete_many({"user_id": user_id})


def user_out(user: dict, profile_complete: bool = False) -> dict[str, Any]:
    return {
        "id": str(user["_id"]),
        "email": user["email"],
        "display_name": user["display_name"],
        "handle": user["handle"],
        "role": user.get("role", "student"),
        # synthetic demo accounts use an undeliverable domain; treat them as verified
        "email_verified": bool(user.get("email_verified")) or user["email"].endswith(DEMO_DOMAIN_SUFFIX),
        "created_at": user["created_at"],
        "consent": {k: v for k, v in user.get("consent", {}).items()},
        "profile_complete": profile_complete,
    }


def user_brief(user: dict | None) -> dict[str, Any]:
    if not user:
        return {"id": None, "display_name": "Deleted user", "handle": None}
    return {"id": str(user["_id"]), "display_name": user["display_name"], "handle": user["handle"]}


async def update_account(db, user: dict, display_name: str | None, handle: str | None) -> dict:
    """Change display name and/or handle. Handles stay unique case-insensitively."""
    update: dict[str, Any] = {}
    if display_name is not None:
        update["display_name"] = display_name
    if handle is not None and handle != user["handle"]:
        key = handle.lower()
        if key != user["handle_key"] and await db.users.find_one({"handle_key": key, "_id": {"$ne": user["_id"]}}, {"_id": 1}):
            raise conflict("That handle is already taken")
        update.update(handle=handle, handle_key=key)
    if not update:
        return user
    try:
        await db.users.update_one({"_id": user["_id"]}, {"$set": update})
    except DuplicateKeyError:
        raise conflict("That handle is already taken") from None
    return {**user, **update}


# -- e-mail verification, passwords, claiming a study profile ------------------------


async def mark_verified(db, user_id) -> None:
    await db.users.update_one({"_id": user_id, "email_verified": {"$ne": True}},
                              {"$set": {"email_verified": True, "email_verified_at": now()}})


async def set_password(db, user_id, password: str) -> None:
    """New password; every session of the account is signed out."""
    await db.users.update_one({"_id": user_id}, {"$set": {"password_hash": hash_password(password),
                                                          "password_changed_at": now()}})
    await destroy_all_sessions(db, user_id)


async def handle_taken(db, handle: str, user_id) -> bool:
    return bool(await db.users.find_one({"handle_key": handle.lower(), "_id": {"$ne": user_id}}, {"_id": 1}))


async def claim(db, user: dict, password: str, handle: str | None) -> dict:
    """Turn a study-form profile into a normal account the respondent can sign in to."""
    update: dict[str, Any] = {
        "password_hash": hash_password(password), "password_changed_at": now(),
        "source": "intake_claimed", "claimed_at": now(),
        "email_verified": True, "email_verified_at": now(),
        "consent.terms_accepted_at": now(),
    }
    if handle and handle.lower() != user.get("handle_key"):
        update.update(handle=handle, handle_key=handle.lower())
    # the filter re-checks that nobody claimed it in between
    try:
        res = await db.users.update_one({"_id": user["_id"], "source": "intake", "password_hash": None}, {"$set": update})
    except DuplicateKeyError:
        raise conflict("That handle is already taken") from None
    if not res.modified_count:
        raise conflict("This profile has already been claimed; sign in instead")
    return await db.users.find_one({"_id": user["_id"]})
