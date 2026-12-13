"""Outgoing e-mail: account verification, password reset, profile claim.

Two backends (``EMAIL_BACKEND``):

* ``console`` (development / tests): nothing is sent. The message is logged and
  kept in an in-memory ``outbox`` so tests and local runs can follow the link.
* ``brevo``: sent through the Brevo HTTP API (https://www.brevo.com) with
  ``BREVO_API_KEY``. Needs no domain: ``EMAIL_FROM`` may be any address you
  verified as a single sender in Brevo (e.g. a Gmail account).
* ``resend``: sent through the Resend HTTP API (https://resend.com) with
  ``RESEND_API_KEY`` from ``EMAIL_FROM`` (a sender on a domain verified in Resend).

Sending never fails a request: errors are logged. Sends are dispatched in the
background so a request takes the same time whether or not an e-mail goes out
(the forgot-password endpoint must not reveal which addresses have accounts).
"""

from __future__ import annotations

import asyncio
import html
import logging
from dataclasses import dataclass, field

from email.utils import parseaddr

import httpx

from app.core.config import Settings

log = logging.getLogger(__name__)

RESEND_URL = "https://api.resend.com/emails"
BREVO_URL = "https://api.brevo.com/v3/smtp/email"


@dataclass
class Email:
    to: str
    subject: str
    text: str
    html: str
    link: str = ""
    kind: str = ""


@dataclass
class Mailer:
    settings: Settings
    outbox: list[Email] = field(default_factory=list)
    _tasks: set = field(default_factory=set)

    @property
    def backend(self) -> str:
        return self.settings.email_backend

    def dispatch(self, email: Email) -> None:
        """Queue an e-mail without waiting for it."""
        if self.backend == "console":
            self.outbox.append(email)
            del self.outbox[:-200]  # keep memory bounded on long dev runs
            log.info("e-mail (console backend, not sent) to=%s subject=%r link=%s", email.to, email.subject, email.link)
            return
        task = asyncio.get_running_loop().create_task(self._send(email))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _request(self, email: Email) -> tuple[str, dict, dict]:
        s = self.settings
        if self.backend == "brevo":
            name, addr = parseaddr(s.email_from)
            payload = {"sender": {"name": name or "Assembl", "email": addr}, "to": [{"email": email.to}],
                       "subject": email.subject, "textContent": email.text, "htmlContent": email.html}
            return BREVO_URL, payload, {"api-key": s.brevo_api_key, "accept": "application/json"}
        payload = {"from": s.email_from, "to": [email.to], "subject": email.subject, "text": email.text, "html": email.html}
        return RESEND_URL, payload, {"Authorization": f"Bearer {s.resend_api_key}"}

    async def _send(self, email: Email) -> None:
        url, payload, headers = self._request(email)
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                r = await client.post(url, json=payload, headers=headers)
            if r.status_code >= 300:
                log.error("e-mail send failed (%s): %s", r.status_code, r.text[:300])
        except httpx.HTTPError as exc:
            log.error("e-mail send failed: %s", exc)

    async def drain(self) -> None:
        """Wait for queued sends (used on shutdown)."""
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    # -- messages -----------------------------------------------------------------

    def link(self, path: str, token: str) -> str:
        # the token travels in the URL fragment, so it never reaches server logs or Referer headers
        return f"{self.settings.app_base_url.rstrip('/')}{path}#token={token}"

    def verify_email(self, to: str, name: str, token: str) -> None:
        link = self.link("/verify-email", token)
        self.dispatch(_compose(to, "verify", "Confirm your e-mail for Assembl", name, link, [
            "Please confirm this e-mail address for your Assembl account.",
        ], "Confirm e-mail", "The link works for 48 hours. If you didn't create an account, ignore this e-mail."))

    def password_reset(self, to: str, name: str, token: str) -> None:
        link = self.link("/reset-password", token)
        self.dispatch(_compose(to, "reset", "Reset your Assembl password", name, link, [
            "Someone asked to reset the password for your Assembl account.",
        ], "Choose a new password", "The link works for 1 hour and only once. If it wasn't you, ignore this e-mail; "
                                     "your password stays the same."))

    def password_changed(self, to: str, name: str) -> None:
        self.dispatch(_compose(to, "changed", "Your Assembl password was changed", name, "", [
            "The password for your Assembl account was just changed and every other session was signed out.",
            "If this wasn't you, reset your password straight away with \"Forgot password\" on the sign-in page.",
        ], "", ""))

    def claim_profile(self, to: str, name: str, token: str) -> None:
        link = self.link("/claim", token)
        self.dispatch(_compose(to, "claim", "Claim your Assembl study profile", name, link, [
            "You filled in the Assembl study form, and your profile is already on Assembl.",
            "Set a password to sign in, edit it, and accept invitations from teams.",
        ], "Claim my profile", "The link works for 24 hours and only once. If you didn't fill in the form, ignore this e-mail."))


def _compose(to: str, kind: str, subject: str, name: str, link: str, lines: list[str], button: str, footer: str) -> Email:
    greet = f"Hi {name}," if name else "Hi,"
    text = "\n\n".join([greet, *lines, *([f"{button}: {link}"] if link else []), *([footer] if footer else []),
                        "- Assembl"])
    esc = html.escape
    body = "".join(f"<p>{esc(line)}</p>" for line in lines)
    if link:
        body += (f'<p><a href="{esc(link, quote=True)}" style="display:inline-block;padding:10px 16px;'
                 f'background:#4f46e5;color:#fff;border-radius:6px;text-decoration:none">{esc(button)}</a></p>'
                 f'<p style="font-size:12px;color:#666">Or paste this link into your browser:<br>{esc(link)}</p>')
    if footer:
        body += f'<p style="font-size:12px;color:#666">{esc(footer)}</p>'
    page = f'<div style="font-family:system-ui,sans-serif;max-width:520px"><p>{esc(greet)}</p>{body}<p>- Assembl</p></div>'
    return Email(to=to, subject=subject, text=text, html=page, link=link, kind=kind)
