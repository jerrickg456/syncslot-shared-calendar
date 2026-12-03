"""Remote MCP server (Streamable HTTP at /mcp) exposing the shared calendar to Claude.

Authentication: every request must carry a user-scoped API key, either as
``Authorization: Bearer ssk_...`` or as ``?key=ssk_...`` (for clients such as the
claude.ai Custom Connector dialog that cannot set headers). The key identifies
the acting user, so bookings made through Claude are attributed to that person
and go through exactly the same conflict engine as the web UI.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from typing import Any

from mcp.server.mcpserver import Context, MCPServer
from mcp_types import ToolAnnotations
from starlette.types import ASGIApp, Receive, Scope, Send

from .google_calendar import CalendarError
from .services import ConflictError, ValidationError
from .timeutil import fmt_local, fmt_range, local_midnight, parse_datetime, resolve_tz

log = logging.getLogger("calendar.mcp")

INSTRUCTIONS = """\
You manage a SHARED Google Calendar used by several people. Every booking is checked for
overlaps against everyone's events (back-to-back is fine).
Workflow:
1. Call get_scheduling_context first in a conversation to learn today's date, the user's
   time zone and working hours. Resolve relative dates ("tomorrow", "today") from it.
2. To ADD: call create_event. If it returns status="conflict", tell the user who holds the
   overlapping slot and the exact time range (use the labels provided), list the suggested
   alternative slots as a numbered list, and ask which one to book. When they choose,
   call create_event again with that suggestion's start/end.
3. To EDIT or REMOVE: first call find_events to get the event_id (prefer the user's own
   events when they say "my"), then update_event / delete_event. If more than one event
   matches, ask which one. update_event can also return status="conflict" - handle it the
   same way as in step 2.
4. Always confirm the final result using the human-readable labels (with time zone).
"""

_KEY_PARAMS = ("key", "api_key", "token")


_GET_CONTAINER = None


def _container(ctx: Context):
    if _GET_CONTAINER is None:
        raise RuntimeError("MCP server not initialised")
    return _GET_CONTAINER()


async def _user(ctx: Context) -> dict:
    request = ctx.request_context.request
    state_user = getattr(getattr(request, "state", None), "ss_user", None) if request is not None else None
    if state_user:
        return state_user
    raise PermissionError("Missing or invalid API key.")


def _ev(ev: dict, tz) -> dict:
    s = parse_datetime(ev["start"], tz)
    e = parse_datetime(ev["end"], tz)
    return {
        "event_id": ev["id"],
        "title": ev["title"],
        "when": fmt_range(s, e, tz) if not ev["all_day"] else f"{s.astimezone(tz):%a %d %b} (all day)",
        "start": s.astimezone(tz).isoformat(),
        "end": e.astimezone(tz).isoformat(),
        "booked_by": ev["owner"].get("name"),
        "booked_by_email": ev["owner"].get("email"),
        "is_mine": ev["is_mine"],
        "description": ev["description"][:300],
    }


def _conflict(payload: dict, action: str) -> dict:
    return {
        "status": "conflict",
        "action_attempted": action,
        "message": payload["message"],
        "requested": payload["requested"]["label"],
        "conflicting_bookings": [
            {"title": c["title"], "booked_by": c["owner"].get("name"), "booked_by_email": c["owner"].get("email"),
             "when": c["label"], "is_yours": c["is_yours"]}
            for c in payload["conflicts"]
        ],
        "suggested_alternatives": [
            {"option": i + 1, "when": s["label"], "start": s["start"], "end": s["end"], "same_day": s["same_day"]}
            for i, s in enumerate(payload["suggestions"])
        ],
        "next_step": "Tell the user who holds the slot, list the alternatives, and ask which one to book. "
                     "Then call the same tool again with the chosen option's start and end.",
    }


def _error(exc: Exception) -> dict:
    msg = getattr(exc, "message", None) or str(exc)
    return {"status": "error", "message": msg}


def build_mcp(get_container) -> MCPServer:
    global _GET_CONTAINER
    _GET_CONTAINER = get_container
    mcp = MCPServer(
        name="shared-calendar",
        title="SyncSlot Shared Calendar",
        instructions=INSTRUCTIONS,
        version="1.0.0",
    )

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    async def get_scheduling_context(ctx: Context) -> dict[str, Any]:
        """Who am I, what time is it now (in my time zone), working hours and who shares the calendar.
        Call this first so relative dates like 'today' or 'tomorrow' resolve correctly."""
        c = _container(ctx)
        user = await _user(ctx)
        tz = c.service.user_tz(user)
        now = datetime.now(tz)
        members = await c.repo.list_users()
        return {
            "you": {"name": user.get("name"), "email": user["email"]},
            "timezone": tz.key,
            "now": now.isoformat(timespec="minutes"),
            "now_label": fmt_local(now, tz),
            "today": now.date().isoformat(),
            "tomorrow": (now.date() + timedelta(days=1)).isoformat(),
            "weekday": now.strftime("%A"),
            "working_hours": f"{c.settings.work_day_start}-{c.settings.work_day_end} {tz.key}",
            "calendar_members": [{"name": m.get("name"), "email": m["email"]} for m in members],
            "notes": "Pass naive local times like 2026-12-04T15:00 plus timezone, or omit timezone to use yours.",
        }

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    async def list_events(ctx: Context, date_from: str | None = None, days: int = 1,
                          timezone: str | None = None) -> dict[str, Any]:
        """List events on the shared calendar for `days` days starting at `date_from` (YYYY-MM-DD,
        default today), shown in `timezone` (IANA name or abbreviation like IST; default: user's)."""
        c = _container(ctx)
        user = await _user(ctx)
        try:
            tz = c.service.user_tz(user, timezone)
            d0 = date.fromisoformat(date_from) if date_from else datetime.now(tz).date()
            days = max(1, min(days, 31))
            events = await c.service.list_events(user, local_midnight(d0, tz), local_midnight(d0 + timedelta(days=days), tz))
        except (ValueError, ValidationError, CalendarError) as exc:
            return _error(exc)
        return {"status": "ok", "timezone": tz.key, "from": d0.isoformat(), "days": days,
                "count": len(events), "events": [_ev(e, tz) for e in events]}

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    async def find_events(ctx: Context, query: str | None = None, date_from: str | None = None, days: int = 14,
                          mine_only: bool = False, timezone: str | None = None) -> dict[str, Any]:
        """Find events by (partial) title to get their event_id before editing or deleting.
        Searches `days` days from `date_from` (default: from today). Set mine_only=true when the
        user says 'my ...'."""
        c = _container(ctx)
        user = await _user(ctx)
        try:
            tz = c.service.user_tz(user, timezone)
            d0 = date.fromisoformat(date_from) if date_from else datetime.now(tz).date()
            days = max(1, min(days, 60))
            events = await c.service.search(user, query=query, start=local_midnight(d0, tz),
                                            end=local_midnight(d0 + timedelta(days=days), tz), mine_only=mine_only)
        except (ValueError, ValidationError, CalendarError) as exc:
            return _error(exc)
        return {"status": "ok", "count": len(events), "matches": [_ev(e, tz) for e in events[:25]],
                "hint": "If several match, ask the user which one." if len(events) > 1 else None}

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    async def check_availability(ctx: Context, start: str, end: str | None = None,
                                 duration_minutes: int | None = None, timezone: str | None = None) -> dict[str, Any]:
        """Check whether a time range is free for everyone on the shared calendar, without booking it.
        Returns conflicting bookings (and who holds them) plus alternative free slots."""
        c = _container(ctx)
        user = await _user(ctx)
        try:
            res = await c.service.check(user, start=start, end=end, duration_minutes=duration_minutes,
                                        timezone=timezone)
        except (ValueError, ValidationError, CalendarError) as exc:
            return _error(exc)
        return _conflict(res, "check") if res["conflict"] else {"status": "free", "message": res["message"],
                                                                 "when": res["requested"]["label"]}

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    async def find_free_slots(ctx: Context, date: str, duration_minutes: int = 60,
                              timezone: str | None = None) -> dict[str, Any]:
        """List free slots of `duration_minutes` on `date` (YYYY-MM-DD) within working hours,
        considering everyone's bookings."""
        c = _container(ctx)
        user = await _user(ctx)
        try:
            from datetime import date as _date

            res = await c.service.free_slots(user, _date.fromisoformat(date), duration_minutes, timezone)
        except (ValueError, ValidationError, CalendarError) as exc:
            return _error(exc)
        return {"status": "ok", **res}

    @mcp.tool(annotations=ToolAnnotations(destructive_hint=False))
    async def create_event(ctx: Context, title: str, start: str, end: str | None = None,
                           duration_minutes: int | None = None, timezone: str | None = None,
                           description: str | None = None) -> dict[str, Any]:
        """Book an event on the shared calendar. `start`/`end` are ISO-8601 local times such as
        2026-12-04T15:00 (interpreted in `timezone`, e.g. 'Asia/Kolkata' or 'IST'; default: user's zone).
        Give either `end` or `duration_minutes` (default 60). If the slot overlaps someone's booking
        the event is NOT created and status='conflict' is returned with alternatives."""
        c = _container(ctx)
        user = await _user(ctx)
        try:
            ev = await c.service.create(user, title=title, start=start, end=end, duration_minutes=duration_minutes,
                                        timezone=timezone, description=description, source="claude_mcp")
        except ConflictError as exc:
            return _conflict(exc.payload, "create")
        except (ValueError, ValidationError, CalendarError) as exc:
            return _error(exc)
        tz = resolve_tz(ev["timezone"])
        return {"status": "created", "event": _ev(ev, tz),
                "message": f"Booked \"{ev['title']}\" for {_ev(ev, tz)['when']}."}

    @mcp.tool(annotations=ToolAnnotations(destructive_hint=False))
    async def update_event(ctx: Context, event_id: str, title: str | None = None, start: str | None = None,
                           end: str | None = None, duration_minutes: int | None = None,
                           timezone: str | None = None, description: str | None = None) -> dict[str, Any]:
        """Edit or reschedule an event by event_id (from find_events). Moving only `start` keeps the
        original duration. Returns status='conflict' with alternatives if the new time overlaps."""
        c = _container(ctx)
        user = await _user(ctx)
        try:
            ev = await c.service.update(user, event_id, title=title, start=start, end=end,
                                        duration_minutes=duration_minutes, timezone=timezone,
                                        description=description, source="claude_mcp")
        except ConflictError as exc:
            return _conflict(exc.payload, "update")
        except (ValueError, ValidationError, CalendarError) as exc:
            return _error(exc)
        tz = resolve_tz(ev["timezone"])
        return {"status": "updated", "event": _ev(ev, tz),
                "message": f"Updated \"{ev['title']}\" - now {_ev(ev, tz)['when']}."}

    @mcp.tool(annotations=ToolAnnotations(destructive_hint=True))
    async def delete_event(ctx: Context, event_id: str) -> dict[str, Any]:
        """Remove an event from the shared calendar by event_id (from find_events)."""
        c = _container(ctx)
        user = await _user(ctx)
        try:
            ev = await c.service.delete(user, event_id, source="claude_mcp")
        except (ValueError, ValidationError, CalendarError) as exc:
            return _error(exc)
        tz = c.service.user_tz(user)
        return {"status": "deleted", "message": f"Cancelled \"{ev['title']}\" ({_ev(ev, tz)['when']})."}

    return mcp


class McpAuthMiddleware:
    """Pure-ASGI guard for /mcp: resolves the user-scoped API key and attaches the user to the request."""

    def __init__(self, app: ASGIApp, get_container):
        self.app = app
        self.get_container = get_container

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        from urllib.parse import parse_qs

        from .deps import resolve_token

        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        token = None
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            token = auth[7:].strip()
        if not token:
            qs = parse_qs(scope.get("query_string", b"").decode())
            for p in _KEY_PARAMS:
                if qs.get(p):
                    token = qs[p][0]
                    break
        resolved = await resolve_token(self.get_container(), token) if token else None
        if not resolved or resolved[1] != "api_key":
            body = json.dumps({"error": "unauthorized",
                               "message": "Provide a user-scoped API key (create one in the web app under "
                                          "'Connect Claude'): Authorization: Bearer ssk_... or ?key=ssk_..."}).encode()
            await send({"type": "http.response.start", "status": 401,
                        "headers": [(b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")]})
            await send({"type": "http.response.body", "body": body})
            return
        scope.setdefault("state", {})["ss_user"] = resolved[0]
        await self.app(scope, receive, send)
