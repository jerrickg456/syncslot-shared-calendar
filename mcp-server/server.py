"""SyncSlot Shared Calendar - local stdio MCP server for Claude Desktop.

A thin bridge: every tool call is forwarded to the deployed backend REST API with the
user's own API key (env SYNCSLOT_API_KEY). Conflict detection, attribution and Google
Calendar sync all happen in the backend, identical to the web UI and the remote /mcp
endpoint.

    SYNCSLOT_API_URL=https://<your-backend>   SYNCSLOT_API_KEY=ssk_...   python server.py
"""

from __future__ import annotations

import logging
import os
import sys
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

for _name in ("httpx", "httpx2", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)

API_URL = os.environ.get("SYNCSLOT_API_URL", "http://localhost:8000").rstrip("/")
API_KEY = os.environ.get("SYNCSLOT_API_KEY", "")
DEFAULT_TZ = os.environ.get("SYNCSLOT_TIMEZONE")  # optional override

if not API_KEY:
    print("SYNCSLOT_API_KEY is not set. Create a key in the web app ('Connect Claude').", file=sys.stderr)

INSTRUCTIONS = """\
You manage a SHARED Google Calendar used by several people. Every booking is checked for
overlaps against everyone's events (back-to-back is fine).
1. Call get_scheduling_context first to learn today's date, the user's time zone and working hours.
2. ADD: create_event. If status="conflict": say who holds the slot and when (use the labels), list
   suggested_alternatives as a numbered list, ask which to book, then call create_event with it.
3. EDIT/REMOVE: find_events -> event_id -> update_event / delete_event. Ask if several match.
4. Confirm results using the human-readable labels (with time zone).
"""

mcp = MCPServer(name="shared-calendar", title="SyncSlot Shared Calendar", instructions=INSTRUCTIONS,
                version="1.0.0")
_http = httpx.AsyncClient(base_url=API_URL, timeout=20.0,
                          headers={"Authorization": f"Bearer {API_KEY}", "User-Agent": "syncslot-mcp/1.0"})


async def _api(method: str, path: str, **kw: Any) -> tuple[int, Any]:
    try:
        r = await _http.request(method, path, **kw)
    except httpx.HTTPError as exc:
        return 0, {"detail": {"message": f"Backend unreachable at {API_URL}: {exc}"}}
    if r.status_code == 204:
        return 204, None
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, {"detail": {"message": r.text[:300]}}


def _err(status: int, body: Any) -> dict:
    detail = (body or {}).get("detail") if isinstance(body, dict) else None
    msg = detail.get("message") if isinstance(detail, dict) else (detail or str(body))
    if status == 401:
        msg = "The API key was rejected. Create a new key in the web app and update SYNCSLOT_API_KEY."
    return {"status": "error", "http_status": status, "message": msg}


async def _tz() -> ZoneInfo:
    if DEFAULT_TZ:
        return ZoneInfo(DEFAULT_TZ)
    status, me = await _api("GET", "/me")
    return ZoneInfo((me or {}).get("timezone") or "Asia/Kolkata") if status == 200 else ZoneInfo("Asia/Kolkata")


def _label(start: str, end: str, tz: ZoneInfo) -> str:
    s = datetime.fromisoformat(start.replace("Z", "+00:00")).astimezone(tz)
    e = datetime.fromisoformat(end.replace("Z", "+00:00")).astimezone(tz)

    def hm(d: datetime) -> str:
        return f"{d.strftime('%I').lstrip('0')}:{d:%M} {d:%p}"

    return f"{s:%a %d %b}, {hm(s)} – {hm(e)} {s.tzname()}"


def _ev(ev: dict, tz: ZoneInfo) -> dict:
    return {"event_id": ev["id"], "title": ev["title"], "when": _label(ev["start"], ev["end"], tz),
            "start": ev["start"], "end": ev["end"], "booked_by": ev["owner"].get("name"),
            "booked_by_email": ev["owner"].get("email"), "is_mine": ev.get("is_mine", False),
            "description": (ev.get("description") or "")[:300]}


def _conflict(payload: dict, action: str) -> dict:
    return {
        "status": "conflict", "action_attempted": action, "message": payload["message"],
        "requested": payload["requested"]["label"],
        "conflicting_bookings": [{"title": c["title"], "booked_by": c["owner"].get("name"),
                                  "booked_by_email": c["owner"].get("email"), "when": c["label"],
                                  "is_yours": c["is_yours"]} for c in payload["conflicts"]],
        "suggested_alternatives": [{"option": i + 1, "when": s["label"], "start": s["start"], "end": s["end"],
                                    "same_day": s["same_day"]} for i, s in enumerate(payload["suggestions"])],
        "next_step": "Tell the user who holds the slot, list the alternatives, ask which one to book, then call "
                     "the same tool again with that option's start and end.",
    }


def _day_range(date_from: str | None, days: int, tz: ZoneInfo) -> tuple[str, str]:
    d0 = date.fromisoformat(date_from) if date_from else datetime.now(tz).date()
    s = datetime.combine(d0, datetime.min.time(), tzinfo=tz)
    return s.isoformat(), (s + timedelta(days=days)).isoformat()


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
async def get_scheduling_context() -> dict[str, Any]:
    """Who am I, current date/time in my time zone, working hours and calendar members. Call first."""
    status, me = await _api("GET", "/me")
    if status != 200:
        return _err(status, me)
    tz = await _tz()
    _, users = await _api("GET", "/users")
    _, cal = await _api("GET", "/calendar")
    now = datetime.now(tz)
    wh = (cal or {}).get("working_hours") or {"start": "09:00", "end": "18:00"}
    return {"you": {"name": me["name"], "email": me["email"]}, "timezone": tz.key,
            "now": now.isoformat(timespec="minutes"), "today": now.date().isoformat(),
            "tomorrow": (now.date() + timedelta(days=1)).isoformat(), "weekday": now.strftime("%A"),
            "working_hours": f"{wh['start']}-{wh['end']} {tz.key}",
            "calendar_members": [{"name": u["name"], "email": u["email"]} for u in (users or [])]}


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
async def list_events(date_from: str | None = None, days: int = 1, timezone: str | None = None) -> dict[str, Any]:
    """List shared-calendar events for `days` days from `date_from` (YYYY-MM-DD, default today)."""
    tz = ZoneInfo(timezone) if timezone and "/" in timezone else await _tz()
    s, e = _day_range(date_from, max(1, min(days, 31)), tz)
    status, body = await _api("GET", "/events", params={"start": s, "end": e})
    if status != 200:
        return _err(status, body)
    return {"status": "ok", "timezone": tz.key, "events": [_ev(x, tz) for x in body["events"]]}


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
async def find_events(query: str | None = None, date_from: str | None = None, days: int = 14,
                      mine_only: bool = False) -> dict[str, Any]:
    """Find events by (partial) title to get an event_id before editing/deleting. mine_only=true for 'my ...'."""
    tz = await _tz()
    s, e = _day_range(date_from, max(1, min(days, 60)), tz)
    status, body = await _api("GET", "/events", params={"start": s, "end": e})
    if status != 200:
        return _err(status, body)
    evs = body["events"]
    if mine_only:
        evs = [x for x in evs if x.get("is_mine")]
    if query:
        words = query.lower().split()
        evs = [x for x in evs if all(w in x["title"].lower() for w in words)] or \
              [x for x in evs if any(w in x["title"].lower() for w in words)]
    return {"status": "ok", "count": len(evs), "matches": [_ev(x, tz) for x in evs[:25]]}


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
async def check_availability(start: str, end: str | None = None, duration_minutes: int | None = None,
                             timezone: str | None = None) -> dict[str, Any]:
    """Check if a time range is free for everyone (no booking is made)."""
    status, body = await _api("POST", "/events/check", json={"start": start, "end": end,
                                                             "duration_minutes": duration_minutes,
                                                             "timezone": timezone})
    if status != 200:
        return _err(status, body)
    return _conflict(body, "check") if body["conflict"] else {"status": "free", "when": body["requested"]["label"]}


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
async def find_free_slots(date: str, duration_minutes: int = 60, timezone: str | None = None) -> dict[str, Any]:
    """Free slots of `duration_minutes` on `date` (YYYY-MM-DD) within working hours."""
    params: dict[str, Any] = {"date": date, "duration_minutes": duration_minutes}
    if timezone:
        params["tz"] = timezone
    status, body = await _api("GET", "/slots", params=params)
    return {"status": "ok", **body} if status == 200 else _err(status, body)


@mcp.tool()
async def create_event(title: str, start: str, end: str | None = None, duration_minutes: int | None = None,
                       timezone: str | None = None, description: str | None = None) -> dict[str, Any]:
    """Book an event. start/end are local ISO times like 2026-12-04T15:00 in `timezone` (e.g. 'IST',
    'Asia/Kolkata'; default: user's zone). Returns status='conflict' with alternatives if it overlaps."""
    status, body = await _api("POST", "/events", json={"title": title, "start": start, "end": end,
                                                       "duration_minutes": duration_minutes, "timezone": timezone,
                                                       "description": description})
    if status == 409:
        return _conflict(body, "create")
    if status != 201:
        return _err(status, body)
    tz = ZoneInfo(body["timezone"])
    return {"status": "created", "event": _ev(body, tz)}


@mcp.tool()
async def update_event(event_id: str, title: str | None = None, start: str | None = None, end: str | None = None,
                       duration_minutes: int | None = None, timezone: str | None = None,
                       description: str | None = None) -> dict[str, Any]:
    """Edit/reschedule by event_id. Moving only `start` keeps the duration. May return status='conflict'."""
    patch = {k: v for k, v in {"title": title, "start": start, "end": end, "duration_minutes": duration_minutes,
                               "timezone": timezone, "description": description}.items() if v is not None}
    status, body = await _api("PATCH", f"/events/{event_id}", json=patch)
    if status == 409:
        return _conflict(body, "update")
    if status != 200:
        return _err(status, body)
    return {"status": "updated", "event": _ev(body, ZoneInfo(body["timezone"]))}


@mcp.tool(annotations=ToolAnnotations(destructive_hint=True))
async def delete_event(event_id: str) -> dict[str, Any]:
    """Remove an event from the shared calendar by event_id."""
    status, body = await _api("DELETE", f"/events/{event_id}")
    return {"status": "deleted", "event_id": event_id} if status == 204 else _err(status, body)


if __name__ == "__main__":
    mcp.run("stdio")
