"""Google Sign-In (OAuth 2.0 authorization-code flow with offline access) + profile endpoints."""

from __future__ import annotations

import logging
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse

from ..deps import Container, current_user, get_container
from ..google_calendar import CalendarError
from ..schemas import DevLogin, ProfileUpdate
from ..security import issue_session_token, new_oauth_state, verify_oauth_state
from ..serialize import public_user
from ..timeutil import tz_name

log = logging.getLogger("calendar.auth")
router = APIRouter(tags=["auth"])
STATE_COOKIE = "ss_oauth_nonce"


def _safe_next(path: str | None) -> str:
    return path if path and path.startswith("/") and not path.startswith("//") else "/"


def _front_redirect(c: Container, fragment: str) -> RedirectResponse:
    return RedirectResponse(f"{c.settings.frontend_url.rstrip('/')}/auth/callback#{fragment}", status_code=302)


@router.get("/auth/google/login", summary="Start Google Sign-In (redirects to Google)")
async def google_login(next: str | None = None, login_hint: str | None = None, c: Container = Depends(get_container)):
    if not c.settings.google_client_id:
        raise HTTPException(503, detail={"code": "oauth_not_configured", "message": "Google OAuth is not configured."})
    state, nonce = new_oauth_state(c.settings, _safe_next(next))
    resp = RedirectResponse(c.oauth.authorization_url(state, login_hint), status_code=302)
    resp.set_cookie(STATE_COOKIE, nonce, max_age=600, httponly=True, secure=c.settings.is_production,
                    samesite="lax", path="/auth")
    return resp


@router.get("/auth/google/callback", include_in_schema=False)
async def google_callback(request: Request, code: str | None = None, state: str | None = None,
                          error: str | None = None, c: Container = Depends(get_container)):
    if error:
        return _front_redirect(c, f"error={quote(error)}")
    data = verify_oauth_state(c.settings, state or "", request.cookies.get(STATE_COOKIE))
    if not code or not data:
        return _front_redirect(c, "error=invalid_state")
    try:
        tokens = await c.oauth.exchange_code(code)
        profile = await c.oauth.userinfo(tokens["access_token"])
    except CalendarError as exc:
        return _front_redirect(c, f"error={quote(exc.message)}")
    granted = set((tokens.get("scope") or "").split())
    if "https://www.googleapis.com/auth/calendar.events" not in granted:
        return _front_redirect(c, "error=" + quote("Calendar permission was not granted. Please allow calendar access."))

    refresh = tokens.get("refresh_token")
    user = await c.repo.upsert_google_user(
        google_sub=profile["sub"], email=profile["email"], name=profile.get("name") or profile["email"],
        picture=profile.get("picture"), refresh_token_enc=c.cipher.encrypt(refresh) if refresh else None,
    )
    if hasattr(c.provider, "remember_access_token"):
        c.provider.remember_access_token(user["_id"], tokens["access_token"], int(tokens.get("expires_in", 3600)))
    await c.repo.log_activity({"actor": {"user_id": user["_id"], "email": user["email"], "name": user["name"],
                                         "color": user.get("color")}, "action": "signed_in", "source": "web"})
    token = issue_session_token(c.settings, user)
    resp = _front_redirect(c, f"token={token}&next={quote(data.get('r', '/'))}")
    resp.delete_cookie(STATE_COOKIE, path="/auth")
    return resp


@router.post("/auth/dev-login", include_in_schema=False)
async def dev_login(body: DevLogin, c: Container = Depends(get_container)):
    """Password-less login for local development with CALENDAR_BACKEND=memory. Disabled in production."""
    if not c.settings.allow_dev_login or c.settings.is_production:
        raise HTTPException(404)
    user = await c.repo.upsert_google_user(google_sub=f"dev:{body.email}", email=body.email, name=body.name,
                                           picture=None, refresh_token_enc=None)
    return {"token": issue_session_token(c.settings, user), "user": public_user(user)}


@router.get("/me", summary="Current user profile")
async def me(user: dict = Depends(current_user)):
    return public_user(user)


@router.patch("/me", summary="Update display name / preferred time zone")
async def update_me(body: ProfileUpdate, user: dict = Depends(current_user), c: Container = Depends(get_container)):
    fields: dict = {}
    if body.timezone is not None:
        try:
            fields["timezone"] = tz_name(body.timezone)
        except ValueError as exc:
            raise HTTPException(422, detail={"code": "invalid_timezone", "message": str(exc)}) from exc
    if body.name:
        fields["name"] = body.name.strip()
    updated = await c.repo.update_user(user["_id"], fields) if fields else user
    return public_user(updated)


@router.get("/users", summary="Members of the shared calendar (with their colors)")
async def users(_: dict = Depends(current_user), c: Container = Depends(get_container)):
    return [public_user(u) for u in await c.repo.list_users()]
