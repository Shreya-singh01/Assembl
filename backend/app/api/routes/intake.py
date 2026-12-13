"""Public study-intake form (Phase 4: needs a deployed URL).

The in-app equivalent of the Google Forms. No login; writes through the same
`app.intake.store`, so web and Google-Form responses land in the same
collections with the same normalisation.

Safeguards:
* off unless INTAKE_ENABLED=true, and never on the synthetic demo database;
* consent to take part is required (422 otherwise);
* a honeypot field (`website`) that people never see: bots fill it, and the
  request is accepted silently but not stored;
* per-IP rate limit; Origin is checked by the existing CSRF middleware.

E-mail is not verified, so intake data is used only for research and never
imported into an account (see docs/data-collection.md).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request
from pydantic import EmailStr, Field, StringConstraints

from app.api.deps import Db, SettingsDep
from app.intake import store
from app.schemas.common import Strict
from app.schemas.profiles import ProfileIn
from app.schemas.projects import ProjectIn

router = APIRouter(prefix="/intake", tags=["intake"])

FORBIDDEN_DBS = {"assembl_demo"}
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
College = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class Consent(Strict):
    participate: bool
    research_use: bool = False
    contact: bool = False


class StudentIntakeIn(Strict):
    email: EmailStr
    display_name: Name
    college: College
    consent: Consent
    profile: ProfileIn
    website: str = Field("", max_length=200, description="honeypot: must stay empty")


class TeamIntakeIn(Strict):
    contact_email: EmailStr
    college: College
    member_emails: list[EmailStr] = Field(default_factory=list, max_length=11)
    consent: Consent
    project: ProjectIn
    website: str = Field("", max_length=200, description="honeypot: must stay empty")


async def _guard(request: Request, settings, body) -> bool:
    """Returns False for a honeypot hit (accept silently, store nothing)."""
    if not settings.intake_enabled or settings.mongodb_db in FORBIDDEN_DBS:
        raise HTTPException(404, "The study form is not open")
    ip = request.client.host if request.client else "?"
    if not await request.app.state.rate_limiter.hit(f"intake:{ip}", settings.intake_rate_limit, 3600):
        raise HTTPException(429, "Too many submissions from this network; please try again later")
    if not body.consent.participate:
        raise HTTPException(422, "Consent to take part is required")
    return not body.website


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@router.get("/status")
async def intake_status(settings: SettingsDep) -> dict:
    return {"open": settings.intake_enabled and settings.mongodb_db not in FORBIDDEN_DBS}


@router.post("/student", status_code=201)
async def submit_student(body: StudentIntakeIn, request: Request, db: Db, settings: SettingsDep) -> dict:
    if not await _guard(request, settings, body):
        return {"stored": True}
    res = await store.save_student(db, {
        "email": str(body.email).lower(), "display_name": body.display_name, "college": body.college,
        "consent": body.consent.model_dump(), "profile_in": body.profile, "source": "web_form", "submitted_at": _now()})
    return {"stored": True, "replaced": res["replaced"], "normalization": res["normalization"]}


@router.post("/team", status_code=201)
async def submit_team(body: TeamIntakeIn, request: Request, db: Db, settings: SettingsDep) -> dict:
    if not await _guard(request, settings, body):
        return {"stored": True}
    contact = str(body.contact_email).lower()
    members = sorted({str(e).lower() for e in body.member_emails} - {contact})
    if 1 + len(members) >= body.project.target_size:
        raise HTTPException(422, "The team is already full (members + you >= target size)")
    try:
        res = await store.save_team(db, {
            "contact_email": contact, "member_emails": members, "college": body.college,
            "consent": body.consent.model_dump(include={"participate", "research_use"}), "project_in": body.project,
            "source": "web_form", "submitted_at": _now()})
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return {"stored": True, "replaced": res["replaced"]}
