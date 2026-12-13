"""/api/v1/invitations - inbox/outbox and responses."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query, Request

from app.api.deps import CurrentUser, Db
from app.schemas.social import InvitationOut
from app.services import teams

router = APIRouter(prefix="/invitations", tags=["invitations"])


@router.get("", response_model=list[InvitationOut])
async def list_invitations(user: CurrentUser, db: Db, box: Literal["received", "sent"] = "received",
                           status: Literal["pending", "accepted", "joined", "not_selected", "declined", "cancelled", "expired"] | None = Query(None)):
    """received = invitations to you + join requests to teams you created; sent = what you sent."""
    return await teams.list_invitations(db, user, box, status)


@router.get("/count")
async def unseen(user: CurrentUser, db: Db) -> dict[str, int]:
    """Invitations waiting on you that you haven't seen yet (drives the nav badge)."""
    return {"total": await teams.unseen_count(db, user)}


@router.post("/seen", status_code=204)
async def mark_seen(user: CurrentUser, db: Db):
    """You opened your invitations: clear the badge until something new arrives."""
    await teams.mark_seen(db, user)


async def _respond(invitation_id: str, action, request: Request, user: dict, db) -> dict:
    inv = await teams.respond(db, request.app.state.notifier, user, invitation_id, action)
    return (await teams.invitations_out(db, [inv]))[0]


@router.post("/{invitation_id}/accept", response_model=InvitationOut, responses={403: {}, 404: {}, 409: {}})
async def accept(invitation_id: str, request: Request, user: CurrentUser, db: Db):
    return await _respond(invitation_id, "accept", request, user, db)


@router.post("/{invitation_id}/decline", response_model=InvitationOut, responses={403: {}, 404: {}, 409: {}})
async def decline(invitation_id: str, request: Request, user: CurrentUser, db: Db):
    return await _respond(invitation_id, "decline", request, user, db)


@router.post("/{invitation_id}/cancel", response_model=InvitationOut, responses={403: {}, 404: {}, 409: {}})
async def cancel(invitation_id: str, request: Request, user: CurrentUser, db: Db):
    return await _respond(invitation_id, "cancel", request, user, db)


@router.post("/{invitation_id}/add-to-team", response_model=InvitationOut, responses={403: {}, 404: {}, 409: {}})
async def add_to_team(invitation_id: str, request: Request, user: CurrentUser, db: Db):
    """Project creator: add a student who accepted (and has been chatting with you) to the team."""
    inv = await teams.add_to_team(db, request.app.state.notifier, user, invitation_id)
    return (await teams.invitations_out(db, [inv]))[0]


@router.post("/{invitation_id}/not-selected", response_model=InvitationOut, responses={403: {}, 404: {}, 409: {}})
async def not_selected(invitation_id: str, request: Request, user: CurrentUser, db: Db):
    """Project creator: close an accepted invitation without adding the student."""
    inv = await teams.not_selected(db, request.app.state.notifier, user, invitation_id)
    return (await teams.invitations_out(db, [inv]))[0]
