"""Single-use e-mail link tokens (verify e-mail, reset password, claim study profile).

Only the SHA-256 digest is stored; the raw token exists only in the link sent
by e-mail. A token is consumed atomically, so a link works once. Expired
tokens are removed by a TTL index on ``expires_at``.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Literal

from app.core.security import new_token, token_digest
from app.services.auth import now

Purpose = Literal["verify", "reset", "claim"]

LIFETIME: dict[str, timedelta] = {
    "verify": timedelta(hours=48),
    "reset": timedelta(hours=1),
    "claim": timedelta(hours=24),
}


async def issue(db, user_id, purpose: Purpose) -> str:
    """New token for this user and purpose; earlier unused ones for the same purpose stop working."""
    await db.email_tokens.delete_many({"user_id": user_id, "purpose": purpose})
    token = new_token()
    await db.email_tokens.insert_one({"_id": token_digest(token), "user_id": user_id, "purpose": purpose,
                                      "created_at": now(), "expires_at": now() + LIFETIME[purpose]})
    return token


def _live(token: str, purpose: Purpose) -> dict:
    return {"_id": token_digest(token), "purpose": purpose, "used_at": None, "expires_at": {"$gt": now()}}


async def peek(db, token: str, purpose: Purpose) -> dict | None:
    """The token's record if it is valid, without using it up."""
    if not token or len(token) > 128:
        return None
    return await db.email_tokens.find_one(_live(token, purpose))


async def consume(db, token: str, purpose: Purpose) -> dict | None:
    """Use the token up; returns its record, or None if unknown, expired, used or for another purpose."""
    if not token or len(token) > 128:
        return None
    return await db.email_tokens.find_one_and_update(_live(token, purpose), {"$set": {"used_at": now()}})


async def revoke_all(db, user_id) -> None:
    await db.email_tokens.delete_many({"user_id": user_id})
