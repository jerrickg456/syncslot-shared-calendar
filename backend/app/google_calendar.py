"""Google Calendar API v3 access (async, via httpx) using each signed-in user's own OAuth tokens.

Every write is performed with the acting user's credentials, so Google Calendar itself
records the true creator (User A vs User B). Refresh tokens are encrypted at rest.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import time as _time
import uuid
from datetime import datetime
from typing import Any, Protocol
from urllib.parse import quote

import httpx
from cryptography.fernet import Fernet, InvalidToken

from .config import Settings
from .db import Repository
from .timeutil import iso_utc, now_utc, parse_datetime, resolve_tz

log = logging.getLogger("calendar.google")

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
CAL_BASE = "https://www.googleapis.com/calendar/v3"
SCOPES = [
    "openid",
    "email",
    "profile",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.readonly",
]


class CalendarError(Exception):
    status_code = 502
    code = "calendar_error"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class EventNotFound(CalendarError):
    status_code = 404
    code = "event_not_found"


class ReauthRequired(CalendarError):
    status_code = 401
    code = "google_reauth_required"


class CalendarPermissionDenied(CalendarError):
    status_code = 403
    code = "calendar_permission_denied"


class TokenCipher:
    def __init__(self, key: bytes):
        self._f = Fernet(key)

    def encrypt(self, value: str) -> str:
        return self._f.encrypt(value.encode()).decode()

    def decrypt(self, value: str) -> str:
        try:
            return self._f.decrypt(value.encode()).decode()
        except InvalidToken as exc:
            raise ReauthRequired("Stored Google credentials could not be decrypted; please sign in again.") from exc


class CalendarProvider(Protocol):
    async def list_events(self, user: dict, time_min: datetime, time_max: datetime) -> list[dict]: ...
    async def get_event(self, user: dict, event_id: str) -> dict: ...
    async def insert_event(self, user: dict, body: dict) -> dict: ...
    async def patch_event(self, user: dict, event_id: str, body: dict) -> dict: ...
    async def delete_event(self, user: dict, event_id: str) -> None: ...
    async def calendar_info(self, user: dict) -> dict: ...
    async def aclose(self) -> None: ...


# --------------------------------------------------------------------------- OAuth


class GoogleOAuth:
    def __init__(self, settings: Settings, http: httpx.AsyncClient):
        self.s = settings
        self.http = http

    def authorization_url(self, state: str, login_hint: str | None = None) -> str:
        from urllib.parse import urlencode

        params = {
            "client_id": self.s.google_client_id,
            "redirect_uri": self.s.google_redirect_uri,
            "response_type": "code",
            "scope": " ".join(SCOPES),
            "access_type": "offline",  # we need a refresh token for MCP calls made later
            "prompt": "consent select_account",
            "include_granted_scopes": "true",
            "state": state,
        }
        if login_hint:
            params["login_hint"] = login_hint
        return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"

    async def exchange_code(self, code: str) -> dict:
        resp = await self.http.post(GOOGLE_TOKEN_URL, data={
            "code": code,
            "client_id": self.s.google_client_id,
            "client_secret": self.s.google_client_secret,
            "redirect_uri": self.s.google_redirect_uri,
            "grant_type": "authorization_code",
        })
        if resp.status_code != 200:
            log.warning("token exchange failed: %s %s", resp.status_code, resp.text[:300])
            raise CalendarError("Google sign-in failed while exchanging the authorization code.")
        return resp.json()

    async def userinfo(self, access_token: str) -> dict:
        resp = await self.http.get(GOOGLE_USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"})
        if resp.status_code != 200:
            raise CalendarError("Could not read the Google profile.")
        return resp.json()


# --------------------------------------------------------------------------- real provider


class GoogleCalendarProvider:
    def __init__(self, settings: Settings, repo: Repository, http: httpx.AsyncClient, cipher: TokenCipher):
        self.s = settings
        self.repo = repo
        self.http = http
        self.cipher = cipher
        self._tokens: dict[str, tuple[str, float]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self.cal_path = f"{CAL_BASE}/calendars/{quote(settings.shared_calendar_id, safe='')}"

    def remember_access_token(self, user_id: str, token: str, expires_in: int) -> None:
        self._tokens[user_id] = (token, _time.monotonic() + max(expires_in - 60, 30))

    async def _access_token(self, user: dict, force: bool = False) -> str:
        uid = user["_id"]
        cached = self._tokens.get(uid)
        if cached and not force and cached[1] > _time.monotonic():
            return cached[0]
        lock = self._locks.setdefault(uid, asyncio.Lock())
        async with lock:  # avoid a refresh stampede when the UI polls every few seconds
            cached = self._tokens.get(uid)
            if cached and not force and cached[1] > _time.monotonic():
                return cached[0]
            fresh = await self.repo.get_user(uid) or user
            enc = fresh.get("refresh_token_enc")
            if not enc:
                raise ReauthRequired("No Google refresh token on file; please sign in again from the web app.")
            resp = await self.http.post(GOOGLE_TOKEN_URL, data={
                "client_id": self.s.google_client_id,
                "client_secret": self.s.google_client_secret,
                "refresh_token": self.cipher.decrypt(enc),
                "grant_type": "refresh_token",
            })
            if resp.status_code != 200:
                body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
                if body.get("error") in {"invalid_grant", "unauthorized_client"}:
                    raise ReauthRequired("Google access was revoked or expired; please sign in again.")
                raise CalendarError(f"Google token refresh failed ({resp.status_code}).")
            data = resp.json()
            self.remember_access_token(uid, data["access_token"], int(data.get("expires_in", 3600)))
            if data.get("refresh_token"):  # Google may rotate it
                await self.repo.update_user(uid, {"refresh_token_enc": self.cipher.encrypt(data["refresh_token"])})
            return data["access_token"]

    async def _request(self, user: dict, method: str, url: str, **kw: Any) -> httpx.Response:
        for attempt in range(3):
            token = await self._access_token(user, force=attempt > 0)
            resp = await self.http.request(method, url, headers={"Authorization": f"Bearer {token}"}, **kw)
            if resp.status_code == 401 and attempt == 0:
                continue  # stale access token -> force refresh once
            if resp.status_code in (429, 500, 502, 503) and attempt < 2:
                await asyncio.sleep(0.4 * (attempt + 1))
                continue
            return resp
        return resp

    @staticmethod
    def _raise_for(resp: httpx.Response, event_id: str | None = None) -> None:
        if resp.status_code < 400:
            return
        if resp.status_code in (404, 410):
            raise EventNotFound(f"Event {event_id or ''} was not found on the shared calendar.".replace("  ", " "))
        if resp.status_code == 403:
            raise CalendarPermissionDenied(
                "Google denied access to the shared calendar. Make sure the calendar is shared with this "
                "account with 'Make changes to events' permission."
            )
        if resp.status_code == 401:
            raise ReauthRequired("Google rejected the stored credentials; please sign in again.")
        raise CalendarError(f"Google Calendar API error {resp.status_code}: {resp.text[:200]}")

    async def list_events(self, user, time_min, time_max):
        items: list[dict] = []
        page: str | None = None
        while True:
            params = {
                "timeMin": iso_utc(time_min),
                "timeMax": iso_utc(time_max),
                "singleEvents": "true",
                "orderBy": "startTime",
                "maxResults": "2500",
                "showDeleted": "false",
            }
            if page:
                params["pageToken"] = page
            resp = await self._request(user, "GET", f"{self.cal_path}/events", params=params)
            self._raise_for(resp)
            data = resp.json()
            items.extend(i for i in data.get("items", []) if i.get("status") != "cancelled")
            page = data.get("nextPageToken")
            if not page:
                return items

    async def get_event(self, user, event_id):
        resp = await self._request(user, "GET", f"{self.cal_path}/events/{quote(event_id, safe='')}")
        self._raise_for(resp, event_id)
        data = resp.json()
        if data.get("status") == "cancelled":
            raise EventNotFound(f"Event {event_id} was deleted.")
        return data

    async def insert_event(self, user, body):
        resp = await self._request(user, "POST", f"{self.cal_path}/events", params={"sendUpdates": "none"}, json=body)
        self._raise_for(resp)
        return resp.json()

    async def patch_event(self, user, event_id, body):
        resp = await self._request(user, "PATCH", f"{self.cal_path}/events/{quote(event_id, safe='')}",
                                   params={"sendUpdates": "none"}, json=body)
        self._raise_for(resp, event_id)
        return resp.json()

    async def delete_event(self, user, event_id):
        resp = await self._request(user, "DELETE", f"{self.cal_path}/events/{quote(event_id, safe='')}",
                                   params={"sendUpdates": "none"})
        self._raise_for(resp, event_id)

    async def calendar_info(self, user):
        resp = await self._request(user, "GET", self.cal_path)
        self._raise_for(resp)
        data = resp.json()
        return {"id": data.get("id"), "summary": data.get("summary"), "timeZone": data.get("timeZone")}

    async def aclose(self) -> None:
        return None


# --------------------------------------------------------------------------- in-memory fake


class MemoryCalendarProvider:
    """Behaves like the Google Calendar events API closely enough for tests and offline demos."""

    def __init__(self, calendar_id: str = "shared-demo@group.calendar.google.com", time_zone: str = "Asia/Kolkata"):
        self.calendar_id = calendar_id
        self.time_zone = time_zone
        self.events: dict[str, dict] = {}

    @staticmethod
    def _instant(part: dict) -> datetime:
        if "dateTime" in part:
            return parse_datetime(part["dateTime"], resolve_tz(part.get("timeZone") or "UTC"))
        return parse_datetime(part["date"] + "T00:00:00", resolve_tz(part.get("timeZone") or "UTC"))

    async def list_events(self, user, time_min, time_max):
        out = [
            copy.deepcopy(e)
            for e in self.events.values()
            if self._instant(e["start"]) < time_max and self._instant(e["end"]) > time_min
        ]
        return sorted(out, key=lambda e: self._instant(e["start"]))

    async def get_event(self, user, event_id):
        if event_id not in self.events:
            raise EventNotFound(f"Event {event_id} was not found on the shared calendar.")
        return copy.deepcopy(self.events[event_id])

    async def insert_event(self, user, body):
        now = iso_utc(now_utc())
        ev = {
            **copy.deepcopy(body),
            "id": uuid.uuid4().hex[:26],
            "status": "confirmed",
            "created": now,
            "updated": now,
            "creator": {"email": user["email"], "displayName": user.get("name")},
            "organizer": {"email": self.calendar_id, "self": True},
            "htmlLink": "https://calendar.google.com/calendar/r",
        }
        self.events[ev["id"]] = ev
        return copy.deepcopy(ev)

    async def patch_event(self, user, event_id, body):
        if event_id not in self.events:
            raise EventNotFound(f"Event {event_id} was not found on the shared calendar.")
        ev = self.events[event_id]
        for k, v in body.items():
            if k == "extendedProperties":
                ev.setdefault("extendedProperties", {}).setdefault("private", {}).update(v.get("private", {}))
            else:
                ev[k] = copy.deepcopy(v)
        ev["updated"] = iso_utc(now_utc())
        return copy.deepcopy(ev)

    async def delete_event(self, user, event_id):
        if self.events.pop(event_id, None) is None:
            raise EventNotFound(f"Event {event_id} was not found on the shared calendar.")

    async def calendar_info(self, user):
        return {"id": self.calendar_id, "summary": "Team Shared Calendar (demo)", "timeZone": self.time_zone}

    async def aclose(self) -> None:
        return None
