"""Application settings, read from environment variables (see ../.env.example)."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"

    # MongoDB. "memory://" uses an in-process mock (tests / zero-install demo; data is lost on restart).
    mongodb_url: str = "memory://"
    mongodb_db: str = "assembl"

    # Optional Redis for rate limiting / multi-instance Socket.IO. Empty = in-process fallback.
    redis_url: str = ""

    # Sessions & cookies
    session_cookie_name: str = "assembl_session"
    session_ttl_hours: int = 24 * 7
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    cookie_domain: str | None = None

    # Comma-separated list of browser origins allowed to call the API.
    cors_origins: str = "http://localhost:5173"

    # Embeddings
    embedding_backend: Literal["sbert", "hashing"] = "sbert"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"

    # Explainable-nudge field experiment (see app/services/experiment.py). Runs only
    # when enabled AND the database is the pilot database.
    experiment_enabled: bool = False
    experiment_db: str = "assembl_pilot"
    # Public study form (POST /api/v1/intake/*): off by default; never served on assembl_demo.
    intake_enabled: bool = False
    intake_rate_limit: int = 10  # submissions per IP per hour
    # C3 congestion-aware recommendations: balance featured candidates across all open teams (min-cost flow).
    market_balancing: bool = False
    market_capacity: int = 2   # teams a candidate is featured to at most
    market_per_slot: int = 3   # featured candidates per open slot

    # E-mail (verification, password reset, profile claim). "console" logs links instead of sending.
    # "brevo" works without owning a domain: verify a single sender address (e.g. a Gmail) in Brevo.
    email_backend: Literal["console", "resend", "brevo"] = "console"
    resend_api_key: str = ""
    brevo_api_key: str = ""
    email_from: str = "Assembl <onboarding@resend.dev>"
    # Public URL of the frontend; e-mailed links point here.
    app_base_url: str = "http://localhost:5173"

    # Limits
    login_rate_limit: int = Field(10, description="login attempts per window per IP+email")
    login_rate_window_s: int = 300
    message_rate_limit: int = 30
    message_rate_window_s: int = 60
    max_message_chars: int = 4000
    recommendation_timeout_s: float = 30.0

    @field_validator("cors_origins")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]

    def check_production(self) -> list[str]:
        problems = []
        if os.environ.get("RENDER"):  # set automatically on every Render service
            if self.environment != "production":
                problems.append("ENVIRONMENT=production must be set on Render")
            if self.mongodb_url.startswith("memory://"):
                problems.append("MONGODB_URL is not set on Render: the in-memory database loses every account on restart")
        if self.environment == "production":
            if not self.cookie_secure:
                problems.append("COOKIE_SECURE must be true in production")
            if self.mongodb_url.startswith("memory://"):
                problems.append("MONGODB_URL must point at a real MongoDB deployment in production")
            if self.cookie_samesite == "none" and not self.cookie_secure:
                problems.append("SameSite=None cookies require Secure")
            key = {"resend": self.resend_api_key, "brevo": self.brevo_api_key}.get(self.email_backend)
            if not key:
                problems.append("EMAIL_BACKEND=brevo with BREVO_API_KEY (or resend with RESEND_API_KEY) is required "
                                "in production (verification and password-reset e-mails)")
            if not self.app_base_url.startswith("https://"):
                problems.append("APP_BASE_URL must be the https:// address of the frontend in production")
        return problems


@lru_cache
def get_settings() -> Settings:
    return Settings()
