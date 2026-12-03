"""Application settings, loaded from environment variables (never hardcoded secrets)."""

from __future__ import annotations

import base64
import hashlib
import logging
from datetime import time
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

log = logging.getLogger("calendar.config")

_INSECURE_JWT_DEFAULT = "dev-insecure-jwt-secret-change-me"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "SyncSlot Shared Calendar API"
    environment: str = "development"  # development | production | test

    # Cloud database. Firebase Cloud Firestore is the default; MongoDB Atlas is also supported.
    # With neither configured, an in-memory store is used (dev/tests only).
    firebase_project_id: str | None = None
    firebase_service_account_json: str | None = None  # key file JSON, raw or base64
    firestore_database: str = "(default)"
    firestore_collection_prefix: str = ""
    mongodb_uri: str | None = None
    mongodb_db: str = "shared_calendar"

    # Google OAuth 2.0 + Calendar
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/auth/google/callback"
    shared_calendar_id: str = ""

    # "google" talks to the real Google Calendar API; "memory" is a local fake (dev/tests).
    calendar_backend: str = "google"

    # Frontend / CORS
    frontend_url: str = "http://localhost:3000"
    cors_origins: str = ""  # extra comma-separated origins

    # Security
    jwt_secret: str = _INSECURE_JWT_DEFAULT
    jwt_ttl_hours: int = 24 * 7
    token_encryption_key: str = ""  # Fernet key for Google refresh tokens at rest
    allow_dev_login: bool = False  # password-less local login; refused in production

    # Scheduling rules
    default_timezone: str = "Asia/Kolkata"
    work_day_start: str = "09:00"
    work_day_end: str = "18:00"
    slot_step_minutes: int = 15
    suggestion_count: int = 3
    events_cache_seconds: float = 2.0

    @property
    def database_backend(self) -> str:
        if self.firebase_service_account_json or self.firebase_project_id:
            return "firestore"
        if self.mongodb_uri:
            return "mongodb"
        return "memory"

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"

    @property
    def work_start_time(self) -> time:
        return time.fromisoformat(self.work_day_start)

    @property
    def work_end_time(self) -> time:
        return time.fromisoformat(self.work_day_end)

    @property
    def allowed_origins(self) -> list[str]:
        origins = {self.frontend_url.rstrip("/")}
        origins.update(o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip())
        return sorted(origins)

    @property
    def fernet_key(self) -> bytes:
        if self.token_encryption_key:
            return self.token_encryption_key.encode()
        # Dev fallback: derive a stable key from the JWT secret (production requires an explicit key).
        digest = hashlib.sha256(("fernet:" + self.jwt_secret).encode()).digest()
        return base64.urlsafe_b64encode(digest)

    def validate_for_runtime(self) -> None:
        problems: list[str] = []
        if self.is_production:
            if self.jwt_secret == _INSECURE_JWT_DEFAULT or len(self.jwt_secret) < 32:
                problems.append("JWT_SECRET must be set to a random string of 32+ chars")
            if not self.token_encryption_key:
                problems.append("TOKEN_ENCRYPTION_KEY must be set (Fernet key)")
            if self.database_backend == "memory":
                problems.append("FIREBASE_SERVICE_ACCOUNT_JSON (or MONGODB_URI) must be set")
            if self.allow_dev_login:
                problems.append("ALLOW_DEV_LOGIN must be false in production")
        if self.calendar_backend == "google":
            for name in ("google_client_id", "google_client_secret", "shared_calendar_id"):
                if not getattr(self, name):
                    problems.append(f"{name.upper()} must be set when CALENDAR_BACKEND=google")
        if problems:
            msg = "Invalid configuration:\n  - " + "\n  - ".join(problems)
            if self.is_production:
                raise RuntimeError(msg)
            log.warning(msg)


@lru_cache
def get_settings() -> Settings:
    return Settings()
