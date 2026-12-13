"""/api/v1/auth - registration, login, logout, current session, account deletion,
e-mail verification, password reset/change and claiming a study-form profile.

Endpoints that take an e-mail address from a signed-out visitor (forgot
password, claim start) always answer 202 the same way, so they cannot be used
to find out which addresses have accounts."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response, status

from app.api.deps import CurrentUser, Db, SettingsDep
from app.core.admins import DEMO_DOMAIN_SUFFIX
from app.core.config import Settings
from app.schemas.auth import (
    AccountUpdateIn,
    ClaimCompleteIn,
    ClaimInfoOut,
    ConsentIn,
    DeleteAccountIn,
    EmailIn,
    LoginIn,
    PasswordChangeIn,
    PasswordResetIn,
    RegisterIn,
    SessionOut,
    TokenIn,
    UserOut,
)
from app.services import account, email_tokens
from app.services import auth as svc
from app.services.profiles import completion

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_cookie(response: Response, settings: Settings, token: str) -> None:
    response.set_cookie(
        settings.session_cookie_name, token, max_age=settings.session_ttl_hours * 3600, httponly=True,
        secure=settings.cookie_secure, samesite=settings.cookie_samesite, domain=settings.cookie_domain, path="/",
    )


async def _profile_ready(db, user_id) -> bool:
    return completion(await db.profiles.find_one({"_id": user_id}))["ready_for_matching"]


@router.post("/register", response_model=SessionOut, status_code=status.HTTP_201_CREATED,
             responses={409: {"description": "E-mail or handle already in use"}})
async def register(data: RegisterIn, request: Request, response: Response, db: Db, settings: SettingsDep):
    if not data.accept_terms:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Please accept the data-use terms to create an account")
    limiter = request.app.state.rate_limiter
    ip = request.client.host if request.client else "?"
    if not await limiter.hit(f"register:{ip}", 20, 3600):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many registrations from this address; try later")
    try:
        user = await svc.register(db, settings, data.email, data.password, data.display_name, data.handle)
    except svc.UnclaimedProfile as exc:
        if await limiter.hit(f"claim-mail:{exc.user['_id']}", 3, 3600):
            await _send_claim(request, db, exc.user)
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "You already have a profile from the Assembl study form. We've e-mailed you a link "
                            "to claim it and set a password.") from None
    request.app.state.mailer.verify_email(user["email"], user["display_name"],
                                          await email_tokens.issue(db, user["_id"], "verify"))
    token, session = await svc.create_session(db, settings, user["_id"])
    _set_cookie(response, settings, token)
    return {"user": svc.user_out(user), "csrf_token": session["csrf_token"]}


@router.post("/login", response_model=SessionOut, responses={401: {}, 429: {}})
async def login(data: LoginIn, request: Request, response: Response, db: Db, settings: SettingsDep):
    ip = request.client.host if request.client else "?"
    key = f"login:{ip}:{data.email.lower()}"
    if not await request.app.state.rate_limiter.hit(key, settings.login_rate_limit, settings.login_rate_window_s):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many login attempts; wait a few minutes")
    user = await svc.authenticate(db, data.email, data.password)
    if user and settings.environment == "production" and user["email"].endswith(DEMO_DOMAIN_SUFFIX):
        user = None  # synthetic accounts share a password published in the repository
    if not user:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect e-mail or password")
    # rotate: a fresh session id on every login (prevents session fixation)
    await svc.destroy_session(db, request.cookies.get(settings.session_cookie_name))
    token, session = await svc.create_session(db, settings, user["_id"])
    _set_cookie(response, settings, token)
    return {"user": svc.user_out(user, await _profile_ready(db, user["_id"])), "csrf_token": session["csrf_token"]}


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(user: CurrentUser, request: Request, response: Response, db: Db, settings: SettingsDep):
    await svc.destroy_session(db, request.cookies.get(settings.session_cookie_name))
    response.delete_cookie(settings.session_cookie_name, path="/", domain=settings.cookie_domain)


@router.get("/me", response_model=SessionOut, responses={401: {}})
async def me(user: CurrentUser, request: Request, db: Db):
    return {"user": svc.user_out(user, await _profile_ready(db, user["_id"])),
            "csrf_token": request.state.session["csrf_token"]}


@router.put("/me", response_model=UserOut, responses={409: {"description": "Handle already taken"}})
async def update_me(data: AccountUpdateIn, user: CurrentUser, db: Db):
    """Change your display name and/or handle."""
    user = await svc.update_account(db, user, data.display_name, data.handle)
    return svc.user_out(user, await _profile_ready(db, user["_id"]))


@router.put("/consent", response_model=UserOut)
async def update_consent(data: ConsentIn, user: CurrentUser, db: Db):
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"consent.research_participation": data.research_participation}})
    user = await db.users.find_one({"_id": user["_id"]})
    return svc.user_out(user, await _profile_ready(db, user["_id"]))


@router.post("/delete-account", status_code=status.HTTP_204_NO_CONTENT, responses={401: {}})
async def delete_account(data: DeleteAccountIn, user: CurrentUser, request: Request, response: Response, db: Db,
                         settings: SettingsDep):
    if not await svc.authenticate(db, user["email"], data.password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect password")
    await account.delete_account(db, request.app.state.notifier, user)
    response.delete_cookie(settings.session_cookie_name, path="/", domain=settings.cookie_domain)


# -- e-mail verification ---------------------------------------------------------------

def _ip(request: Request) -> str:
    return request.client.host if request.client else "?"


async def _limit(request: Request, key: str, limit: int, window_s: int) -> None:
    if not await request.app.state.rate_limiter.hit(key, limit, window_s):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests; please wait and try again")


async def _send_claim(request: Request, db, user: dict) -> None:
    request.app.state.mailer.claim_profile(user["email"], user.get("display_name", ""),
                                           await email_tokens.issue(db, user["_id"], "claim"))


@router.post("/verify-email", status_code=status.HTTP_204_NO_CONTENT, responses={400: {}})
async def verify_email(data: TokenIn, request: Request, db: Db):
    """Confirm the address with the token from the verification e-mail (no sign-in needed)."""
    await _limit(request, f"token:{_ip(request)}", 30, 3600)
    record = await email_tokens.consume(db, data.token, "verify")
    if not record:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This link is invalid or has expired; request a new one")
    await svc.mark_verified(db, record["user_id"])


@router.post("/resend-verification", status_code=status.HTTP_204_NO_CONTENT, responses={429: {}})
async def resend_verification(user: CurrentUser, request: Request, db: Db):
    if user.get("email_verified"):
        return
    await _limit(request, f"verify-mail:{user['_id']}", 3, 3600)
    request.app.state.mailer.verify_email(user["email"], user["display_name"],
                                          await email_tokens.issue(db, user["_id"], "verify"))


# -- passwords -------------------------------------------------------------------------

@router.post("/password/forgot", status_code=status.HTTP_202_ACCEPTED, responses={429: {}})
async def forgot_password(data: EmailIn, request: Request, db: Db):
    """E-mail a reset link (1 hour, single use) if the address has an account. Always 202."""
    await _limit(request, f"forgot:{_ip(request)}", 10, 3600)
    email = data.email.strip().lower()
    user = await db.users.find_one({"email": email})
    if user and await request.app.state.rate_limiter.hit(f"forgot-mail:{email}", 3, 3600):
        if svc.is_unclaimed(user):
            await _send_claim(request, db, user)      # a study profile without a password: offer the claim instead
        elif user.get("password_hash"):
            request.app.state.mailer.password_reset(email, user["display_name"],
                                                    await email_tokens.issue(db, user["_id"], "reset"))
    return {"detail": "If that address has an account, we've sent a link to reset the password."}


@router.post("/password/reset", status_code=status.HTTP_204_NO_CONTENT, responses={400: {}})
async def reset_password(data: PasswordResetIn, request: Request, db: Db):
    """Set a new password with the e-mailed token. Signs out every session; sign in again afterwards."""
    await _limit(request, f"token:{_ip(request)}", 30, 3600)
    record = await email_tokens.consume(db, data.token, "reset")
    user = record and await db.users.find_one({"_id": record["user_id"]})
    if not user or not user.get("password_hash"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This link is invalid or has expired; request a new one")
    await svc.set_password(db, user["_id"], data.new_password)
    await svc.mark_verified(db, user["_id"])           # the link proved they own the inbox
    await email_tokens.revoke_all(db, user["_id"])
    request.app.state.mailer.password_changed(user["email"], user["display_name"])


@router.post("/password/change", response_model=SessionOut, responses={401: {}, 429: {}})
async def change_password(data: PasswordChangeIn, user: CurrentUser, request: Request, response: Response, db: Db,
                          settings: SettingsDep):
    """Change the password while signed in. Other sessions are signed out; this one gets a fresh session."""
    await _limit(request, f"login:{_ip(request)}:{user['email']}", settings.login_rate_limit, settings.login_rate_window_s)
    if not await svc.authenticate(db, user["email"], data.current_password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Your current password is incorrect")
    if data.new_password == data.current_password:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose a password different from the current one")
    await svc.set_password(db, user["_id"], data.new_password)
    await email_tokens.revoke_all(db, user["_id"])
    request.app.state.mailer.password_changed(user["email"], user["display_name"])
    token, session = await svc.create_session(db, settings, user["_id"])
    _set_cookie(response, settings, token)
    return {"user": svc.user_out(user, await _profile_ready(db, user["_id"])), "csrf_token": session["csrf_token"]}


# -- claiming a study-form profile -----------------------------------------------------

@router.post("/claim/start", status_code=status.HTTP_202_ACCEPTED, responses={429: {}})
async def claim_start(data: EmailIn, request: Request, db: Db):
    """E-mail a claim link if this address has an unclaimed study-form profile. Always 202."""
    await _limit(request, f"forgot:{_ip(request)}", 10, 3600)
    email = data.email.strip().lower()
    user = await db.users.find_one({"email": email})
    if user and svc.is_unclaimed(user) and await request.app.state.rate_limiter.hit(f"claim-mail:{user['_id']}", 3, 3600):
        await _send_claim(request, db, user)
    return {"detail": "If that address filled in the study form, we've sent a link to claim the profile."}


def _mask(email: str) -> str:
    local, _, domain = email.partition("@")
    return f"{local[:2]}{'*' * max(1, len(local) - 2)}@{domain}"


async def _claimable(db, token: str) -> tuple[dict, dict]:
    record = await email_tokens.peek(db, token, "claim")
    user = record and await db.users.find_one({"_id": record["user_id"]})
    if not user or not svc.is_unclaimed(user):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This link is invalid, has expired or was already used")
    return record, user


@router.post("/claim/info", response_model=ClaimInfoOut, responses={400: {}})
async def claim_info(data: TokenIn, request: Request, db: Db):
    """Who the claim link is for (shown on the claim page before choosing a password)."""
    await _limit(request, f"token:{_ip(request)}", 30, 3600)
    _, user = await _claimable(db, data.token)
    return {"display_name": user["display_name"], "handle": user["handle"], "email_hint": _mask(user["email"])}


@router.post("/claim/complete", response_model=SessionOut, responses={400: {}, 409: {}})
async def claim_complete(data: ClaimCompleteIn, request: Request, response: Response, db: Db, settings: SettingsDep):
    """Set a password (and optionally a new handle) for a study profile, then sign in."""
    if not data.accept_terms:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Please accept the data-use terms to create an account")
    await _limit(request, f"token:{_ip(request)}", 30, 3600)
    _, user = await _claimable(db, data.token)
    if data.handle and await svc.handle_taken(db, data.handle, user["_id"]):
        raise HTTPException(status.HTTP_409_CONFLICT, "That handle is already taken")
    if not await email_tokens.consume(db, data.token, "claim"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This link is invalid, has expired or was already used")
    user = await svc.claim(db, user, data.password, data.handle)
    await email_tokens.revoke_all(db, user["_id"])
    await svc.destroy_session(db, request.cookies.get(settings.session_cookie_name))
    token, session = await svc.create_session(db, settings, user["_id"])
    _set_cookie(response, settings, token)
    return {"user": svc.user_out(user, await _profile_ready(db, user["_id"])), "csrf_token": session["csrf_token"]}
