"""Shared application container + authentication dependencies."""

from __future__ import annotations

from dataclasses import dataclass

import httpx
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import Settings
from .db import Repository
from .google_calendar import CalendarProvider, GoogleOAuth, TokenCipher
from .security import decode_session_token, hash_api_key, looks_like_api_key
from .services import EventService


@dataclass
class Container:
    settings: Settings
    repo: Repository
    provider: CalendarProvider
    service: EventService
    oauth: GoogleOAuth
    cipher: TokenCipher
    http: httpx.AsyncClient


def get_container(request: Request) -> Container:
    return request.app.state.container


bearer = HTTPBearer(auto_error=False)


async def resolve_token(c: Container, token: str | None) -> tuple[dict, str] | None:
    """Resolve a bearer token (session JWT or user-scoped API key) to (user, auth_kind)."""
    if not token:
        return None
    if looks_like_api_key(token):
        key = await c.repo.find_api_key(hash_api_key(token))
        if not key:
            return None
        user = await c.repo.get_user(key["user_id"])
        if not user:
            return None
        await c.repo.touch_api_key(key["_id"])
        return user, "api_key"
    claims = decode_session_token(c.settings, token)
    if not claims:
        return None
    user = await c.repo.get_user(claims["sub"])
    return (user, "session") if user else None


async def current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    c: Container = Depends(get_container),
) -> dict:
    resolved = await resolve_token(c, creds.credentials if creds else None)
    if not resolved:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail={"code": "unauthorized",
                                                                   "message": "Sign in or provide a valid API key."},
                            headers={"WWW-Authenticate": "Bearer"})
    user, kind = resolved
    request.state.auth_kind = kind
    return user


def request_source(request: Request) -> str:
    """Attribute writes: API-key traffic comes from the MCP bridge (Claude), sessions from the web app."""
    return "claude_mcp" if getattr(request.state, "auth_kind", None) == "api_key" else "web"
