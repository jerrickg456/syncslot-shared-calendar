"""Session JWTs, user-scoped API keys (for the MCP server) and OAuth state handling."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta

import jwt

from .config import Settings
from .timeutil import now_utc

API_KEY_PREFIX = "ssk_"
JWT_ALG = "HS256"
JWT_AUDIENCE = "syncslot-web"


def issue_session_token(settings: Settings, user: dict) -> str:
    now = now_utc()
    payload = {
        "sub": user["_id"],
        "email": user["email"],
        "aud": JWT_AUDIENCE,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=settings.jwt_ttl_hours)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=JWT_ALG)


def decode_session_token(settings: Settings, token: str) -> dict | None:
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=[JWT_ALG], audience=JWT_AUDIENCE)
    except jwt.PyJWTError:
        return None


def generate_api_key() -> tuple[str, str, str]:
    """Return (plaintext_key, sha256_hash, display_prefix). Only the hash is stored."""
    raw = API_KEY_PREFIX + secrets.token_urlsafe(32)
    return raw, hash_api_key(raw), raw[: len(API_KEY_PREFIX) + 6]


def hash_api_key(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def looks_like_api_key(token: str) -> bool:
    return token.startswith(API_KEY_PREFIX)


def new_oauth_state(settings: Settings, redirect_path: str) -> tuple[str, str]:
    """Return (state_param, nonce_cookie). The state is a short-lived signed JWT bound to the nonce cookie."""
    nonce = secrets.token_urlsafe(24)
    state = jwt.encode(
        {"n": nonce, "r": redirect_path, "exp": int((now_utc() + timedelta(minutes=10)).timestamp())},
        settings.jwt_secret,
        algorithm=JWT_ALG,
    )
    return state, nonce


def verify_oauth_state(settings: Settings, state: str, nonce_cookie: str | None) -> dict | None:
    try:
        data = jwt.decode(state, settings.jwt_secret, algorithms=[JWT_ALG])
    except jwt.PyJWTError:
        return None
    if not nonce_cookie or not hmac.compare_digest(data.get("n", ""), nonce_cookie):
        return None
    return data
