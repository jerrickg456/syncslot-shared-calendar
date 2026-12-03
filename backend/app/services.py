"""Event orchestration: Google Calendar sync + conflict engine + metadata/audit persistence.

Both the REST API (web frontend) and the MCP server (Claude) call into this one service,
so conflict rules, attribution and logging are identical for every entry point.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time as _time
from datetime import date, datetime, timedelta
from typing import Any, Callable
from zoneinfo import ZoneInfo

from . import conflicts as engine
from .config import Settings
from .db import USER_COLORS, Repository
from .google_calendar import CalendarProvider, EventNotFound
from .timeutil import fmt_range, iso_utc, local_midnight, now_utc, parse_datetime, resolve_tz

log = logging.getLogger("calendar.service")

DEFAULT_DURATION_MIN = 60


class ConflictError(Exception):
    """Raised when a create/update would overlap an existing booking."""

    def __init__(self, payload: dict):
        super().__init__(payload.get("message", "Scheduling conflict"))
        self.payload = payload


class ValidationError(Exception):
    pass


def _color_for(email: str) -> str:
    h = int(hashlib.sha1(email.lower().encode()).hexdigest(), 16)
    return USER_COLORS[h % len(USER_COLORS)]


def _actor(user: dict) -> dict:
    return {"user_id": user["_id"], "email": user["email"], "name": user.get("name") or user["email"],
            "color": user.get("color")}


class EventService:
    def __init__(self, settings: Settings, repo: Repository, provider: CalendarProvider,
                 clock: Callable[[], datetime] = now_utc):
        self.s = settings
        self.repo = repo
        self.provider = provider
        self.clock = clock
        self._cache: dict[tuple[str, str], tuple[float, list[dict]]] = {}
        self._write_lock = asyncio.Lock()
        self.revision = 0  # bumps on every write made through this API

    # ------------------------------------------------------------------ helpers

    def user_tz(self, user: dict | None, override: str | None = None) -> ZoneInfo:
        try:
            return resolve_tz(override or (user or {}).get("timezone") or self.s.default_timezone)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

    def _invalidate(self) -> None:
        self._cache.clear()
        self.revision += 1

    async def _people(self) -> dict[str, dict]:
        return {u["email"].lower(): u for u in await self.repo.list_users()}

    def _person(self, email: str | None, display: str | None, people: dict[str, dict]) -> dict:
        if not email:
            return {"user_id": None, "email": None, "name": display or "Unknown", "color": "#8A8F98",
                    "registered": False}
        u = people.get(email.lower())
        if u:
            return {"user_id": u["_id"], "email": u["email"], "name": u.get("name") or u["email"],
                    "color": u.get("color") or _color_for(email), "picture": u.get("picture"), "registered": True}
        return {"user_id": None, "email": email, "name": display or email.split("@")[0], "color": _color_for(email),
                "registered": False}

    def _instant(self, part: dict, fallback_tz: str) -> tuple[datetime, bool, str]:
        tzname = part.get("timeZone") or fallback_tz
        tz = resolve_tz(tzname, self.s.default_timezone)
        if "dateTime" in part:
            return parse_datetime(part["dateTime"], tz), False, tz.key
        return local_midnight(date.fromisoformat(part["date"]), tz), True, tz.key

    def normalize(self, raw: dict, meta: dict | None, people: dict[str, dict], viewer: dict | None = None) -> dict:
        start, all_day, tzname = self._instant(raw.get("start", {}), self.s.default_timezone)
        end, _, _ = self._instant(raw.get("end", {}), tzname)
        private = (raw.get("extendedProperties") or {}).get("private") or {}
        creator = raw.get("creator") or {}
        if meta and meta.get("created_by"):
            owner = self._person(meta["created_by"].get("email"), meta["created_by"].get("name"), people)
        elif private.get("ss_owner_email"):
            owner = self._person(private["ss_owner_email"], private.get("ss_owner_name"), people)
        else:
            owner = self._person(creator.get("email"), creator.get("displayName"), people)
        updated_by = None
        if meta and meta.get("updated_by"):
            updated_by = self._person(meta["updated_by"].get("email"), meta["updated_by"].get("name"), people)
        source = (meta or {}).get("source") or private.get("ss_source") or "google_calendar"
        return {
            "id": raw["id"],
            "title": raw.get("summary") or "(No title)",
            "description": raw.get("description") or "",
            "start": iso_utc(start),
            "end": iso_utc(end),
            "timezone": tzname,
            "all_day": all_day,
            "blocks_time": (not all_day) and raw.get("transparency") != "transparent",
            "owner": owner,
            "updated_by": updated_by,
            "source": source,
            "html_link": raw.get("htmlLink"),
            "created": raw.get("created"),
            "updated": raw.get("updated"),
            "is_mine": bool(viewer and owner.get("email") and owner["email"].lower() == viewer["email"].lower()),
        }

    @staticmethod
    def to_busy(ev: dict) -> engine.BusyEvent:
        return engine.BusyEvent(
            id=ev["id"],
            title=ev["title"],
            start=parse_datetime(ev["start"], ZoneInfo("UTC")),
            end=parse_datetime(ev["end"], ZoneInfo("UTC")),
            owner_email=ev["owner"].get("email"),
            owner_name=ev["owner"].get("name"),
            blocks_time=ev["blocks_time"],
        )

    async def _fetch(self, user: dict, time_min: datetime, time_max: datetime, *, fresh: bool) -> list[dict]:
        key = (iso_utc(time_min), iso_utc(time_max))
        hit = self._cache.get(key)
        if not fresh and hit and hit[0] > _time.monotonic():
            raws = hit[1]
        else:
            raws = await self.provider.list_events(user, time_min, time_max)
            self._cache[key] = (_time.monotonic() + self.s.events_cache_seconds, raws)
            if len(self._cache) > 256:
                self._cache.pop(next(iter(self._cache)))
        metas = await self.repo.get_event_meta([r["id"] for r in raws])
        people = await self._people()
        return [self.normalize(r, metas.get(r["id"]), people, user) for r in raws]

    def _parse_range(self, start: str | datetime, end: str | datetime | None, duration: int | None,
                     tz: ZoneInfo) -> tuple[datetime, datetime]:
        try:
            s = parse_datetime(start, tz)
            if end:
                e = parse_datetime(end, tz)
            else:
                e = s + timedelta(minutes=duration or DEFAULT_DURATION_MIN)
            engine.validate_range(s, e)
        except ValueError as exc:
            raise ValidationError(f"Invalid date/time: {exc}") from exc
        return s, e

    def _conflict_payload(self, user: dict, title: str, start: datetime, end: datetime, tz: ZoneInfo,
                          result: engine.ConflictResult, events_by_id: dict[str, dict]) -> dict:
        items = []
        for c in result.conflicts:
            ev = events_by_id.get(c.id, {})
            owner = ev.get("owner") or {"name": c.owner_name, "email": c.owner_email}
            is_yours = bool(owner.get("email") and owner["email"].lower() == user["email"].lower())
            items.append({
                "event_id": c.id,
                "title": c.title,
                "owner": owner,
                "is_yours": is_yours,
                "start": iso_utc(c.start),
                "end": iso_utc(c.end),
                "label": fmt_range(c.start, c.end, tz),
            })
        first = items[0]
        who = "your own" if first["is_yours"] else f"{first['owner'].get('name') or 'another user'}'s"
        message = (f"That time slot overlaps with {who} booking \"{first['title']}\" ({first['label']}).")
        if len(items) > 1:
            message += f" It also overlaps {len(items) - 1} other booking(s)."
        return {
            "conflict": True,
            "message": message,
            "requested": {"title": title, "start": iso_utc(start), "end": iso_utc(end), "timezone": tz.key,
                          "label": fmt_range(start, end, tz)},
            "conflicts": items,
            "suggestions": [
                {"start": iso_utc(s.start), "end": iso_utc(s.end), "label": fmt_range(s.start, s.end, tz),
                 "same_day": s.same_day}
                for s in result.suggestions
            ],
            "working_hours": f"{self.s.work_day_start}–{self.s.work_day_end} {tz.key}",
        }

    async def _analyse(self, user: dict, title: str, start: datetime, end: datetime, tz: ZoneInfo,
                       exclude_id: str | None = None) -> tuple[engine.ConflictResult, dict]:
        # Look at the whole requested local day plus a lookahead week so suggestions can be computed.
        day = start.astimezone(tz).date()
        window_start = min(local_midnight(day, tz), start)
        window_end = max(local_midnight(day + timedelta(days=8), tz), end)
        events = await self._fetch(user, window_start, window_end, fresh=True)
        result = engine.analyse(
            start, end, [self.to_busy(e) for e in events], tz,
            exclude_id=exclude_id, now=self.clock(),
            work_start=self.s.work_start_time, work_end=self.s.work_end_time,
            step_minutes=self.s.slot_step_minutes, count=self.s.suggestion_count,
        )
        payload = self._conflict_payload(user, title, start, end, tz, result, {e["id"]: e for e in events}) \
            if result.has_conflict else {}
        return result, payload

    async def _record_conflict(self, user: dict, action: str, source: str, payload: dict) -> None:
        await self.repo.log_conflict({"actor": _actor(user), "action": action, "source": source,
                                      "requested": payload["requested"], "conflicts": payload["conflicts"],
                                      "suggestions": payload["suggestions"], "message": payload["message"]})
        await self.repo.log_activity({"actor": _actor(user), "action": "conflict_blocked", "source": source,
                                      "title": payload["requested"]["title"],
                                      "start": payload["requested"]["start"], "end": payload["requested"]["end"],
                                      "details": payload["message"]})

    @staticmethod
    def _body(title: str, description: str | None, start: datetime, end: datetime, tz: ZoneInfo) -> dict:
        body: dict[str, Any] = {
            "summary": title,
            "start": {"dateTime": start.astimezone(tz).isoformat(), "timeZone": tz.key},
            "end": {"dateTime": end.astimezone(tz).isoformat(), "timeZone": tz.key},
        }
        if description is not None:
            body["description"] = description
        return body

    # ------------------------------------------------------------------ queries

    async def list_events(self, user: dict, start: datetime, end: datetime) -> list[dict]:
        if end <= start:
            raise ValidationError("end must be after start")
        if end - start > timedelta(days=62):
            raise ValidationError("Range too large (max 62 days)")
        return await self._fetch(user, start, end, fresh=False)

    async def get_event(self, user: dict, event_id: str) -> dict:
        raw = await self.provider.get_event(user, event_id)
        metas = await self.repo.get_event_meta([event_id])
        return self.normalize(raw, metas.get(event_id), await self._people(), user)

    async def check(self, user: dict, *, start: str, end: str | None, duration_minutes: int | None,
                    timezone: str | None, exclude_event_id: str | None = None, title: str = "New event") -> dict:
        tz = self.user_tz(user, timezone)
        s, e = self._parse_range(start, end, duration_minutes, tz)
        result, payload = await self._analyse(user, title, s, e, tz, exclude_event_id)
        if result.has_conflict:
            return payload
        return {"conflict": False, "message": "That time is free for everyone on the shared calendar.",
                "requested": {"title": title, "start": iso_utc(s), "end": iso_utc(e), "timezone": tz.key,
                              "label": fmt_range(s, e, tz)},
                "conflicts": [], "suggestions": []}

    async def free_slots(self, user: dict, day: date, duration_minutes: int, timezone: str | None,
                         limit: int = 12) -> dict:
        tz = self.user_tz(user, timezone)
        if not 5 <= duration_minutes <= 600:
            raise ValidationError("duration_minutes must be between 5 and 600")
        events = await self._fetch(user, local_midnight(day, tz), local_midnight(day + timedelta(days=1), tz),
                                   fresh=True)
        slots = engine.free_slots_for_day(
            day, timedelta(minutes=duration_minutes), [self.to_busy(e) for e in events], tz,
            work_start=self.s.work_start_time, work_end=self.s.work_end_time,
            step_minutes=30, now=self.clock(), limit=limit,
        )
        return {
            "date": day.isoformat(), "timezone": tz.key, "duration_minutes": duration_minutes,
            "working_hours": f"{self.s.work_day_start}–{self.s.work_day_end}",
            "slots": [{"start": iso_utc(s.start), "end": iso_utc(s.end), "label": fmt_range(s.start, s.end, tz)}
                      for s in slots],
            "busy": [{"event_id": e["id"], "title": e["title"], "owner": e["owner"]["name"],
                      "label": fmt_range(parse_datetime(e["start"], tz), parse_datetime(e["end"], tz), tz)}
                     for e in events if e["blocks_time"]],
        }

    async def search(self, user: dict, *, query: str | None, start: datetime, end: datetime,
                     mine_only: bool = False) -> list[dict]:
        events = await self._fetch(user, start, end, fresh=True)
        if mine_only:
            events = [e for e in events if e["is_mine"]]
        if query:
            words = [w for w in query.lower().split() if w]
            events = [e for e in events if all(w in e["title"].lower() for w in words)] or \
                     [e for e in events if any(w in e["title"].lower() for w in words)]
        return events

    # ------------------------------------------------------------------ commands

    async def create(self, user: dict, *, title: str, start: str, end: str | None = None,
                     duration_minutes: int | None = None, timezone: str | None = None,
                     description: str | None = None, source: str = "web") -> dict:
        title = (title or "").strip()
        if not title:
            raise ValidationError("Title is required")
        tz = self.user_tz(user, timezone)
        s, e = self._parse_range(start, end, duration_minutes, tz)

        async with self._write_lock:  # serialise check-then-write inside this instance
            result, payload = await self._analyse(user, title, s, e, tz)
            if result.has_conflict:
                await self._record_conflict(user, "create", source, payload)
                raise ConflictError(payload)
            body = self._body(title, description or "", s, e, tz)
            body["extendedProperties"] = {"private": {
                "ss_owner_email": user["email"], "ss_owner_name": user.get("name") or user["email"],
                "ss_source": source,
            }}
            raw = await self.provider.insert_event(user, body)
            self._invalidate()
            await self._verify_no_race(user, raw, title, s, e, tz, source)

        now = now_utc()
        meta = await self.repo.upsert_event_meta(raw["id"], {
            "calendar_id": self.s.shared_calendar_id, "title": title, "start": s, "end": e, "timezone": tz.key,
            "updated_at": now, "deleted": False,
        }, on_insert={"created_by": _actor(user), "created_at": now, "source": source})
        await self.repo.log_activity({"actor": _actor(user), "action": "created", "source": source,
                                      "event_id": raw["id"], "title": title, "start": iso_utc(s), "end": iso_utc(e),
                                      "timezone": tz.key})
        return self.normalize(raw, meta, await self._people(), user)

    async def _verify_no_race(self, user: dict, raw: dict, title: str, s: datetime, e: datetime, tz: ZoneInfo,
                              source: str) -> None:
        """Guard against a concurrent write from another instance / Google Calendar landing between
        our check and our insert: if an overlapping event created *earlier* now exists, roll back."""
        events = await self._fetch(user, s, e, fresh=True)
        mine_created = raw.get("created") or ""
        rivals = [ev for ev in events if ev["id"] != raw["id"] and ev["blocks_time"]
                  and engine.overlaps(s, e, parse_datetime(ev["start"], tz), parse_datetime(ev["end"], tz))
                  and (ev.get("created") or "") <= mine_created]
        if not rivals:
            return
        log.warning("race detected creating %s; rolling back", raw["id"])
        try:
            await self.provider.delete_event(user, raw["id"])
        except EventNotFound:
            pass
        self._invalidate()
        result, payload = await self._analyse(user, title, s, e, tz)
        if result.has_conflict:
            await self._record_conflict(user, "create", source, payload)
            raise ConflictError(payload)

    async def update(self, user: dict, event_id: str, *, title: str | None = None, start: str | None = None,
                     end: str | None = None, duration_minutes: int | None = None, timezone: str | None = None,
                     description: str | None = None, source: str = "web") -> dict:
        current = await self.get_event(user, event_id)
        tz = self.user_tz(user, timezone or current["timezone"])
        cur_s = parse_datetime(current["start"], tz)
        cur_e = parse_datetime(current["end"], tz)
        new_title = (title.strip() if title is not None else current["title"]) or current["title"]

        if start is not None or end is not None or duration_minutes is not None or timezone is not None:
            # A timezone change without a new start keeps the absolute instant (only the label zone changes).
            try:
                s = parse_datetime(start, tz) if start else cur_s
                e = parse_datetime(end, tz) if end else None
            except ValueError as exc:
                raise ValidationError(f"Invalid date/time: {exc}") from exc
            if e is not None:
                pass  # explicit end wins
            elif duration_minutes is not None:
                e = s + timedelta(minutes=duration_minutes)
            else:
                e = s + (cur_e - cur_s)  # moving an event keeps its duration
            try:
                engine.validate_range(s, e)
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
        else:
            s, e = cur_s, cur_e

        times_changed = (s, e) != (cur_s, cur_e)
        async with self._write_lock:
            if times_changed:
                result, payload = await self._analyse(user, new_title, s, e, tz, exclude_id=event_id)
                if result.has_conflict:
                    await self._record_conflict(user, "update", source, payload)
                    raise ConflictError(payload)
            body: dict[str, Any] = {"summary": new_title}
            if description is not None:
                body["description"] = description
            if times_changed or timezone is not None:
                body.update({k: v for k, v in self._body(new_title, None, s, e, tz).items() if k in ("start", "end")})
            body["extendedProperties"] = {"private": {
                "ss_owner_email": current["owner"].get("email") or user["email"],
                "ss_owner_name": current["owner"].get("name") or user.get("name") or "",
                "ss_source": current["source"] if current["source"] != "google_calendar" else source,
                "ss_updated_by": user["email"],
            }}
            raw = await self.provider.patch_event(user, event_id, body)
            self._invalidate()

        now = now_utc()
        owner = current["owner"]
        meta = await self.repo.upsert_event_meta(event_id, {
            "title": new_title, "start": s, "end": e, "timezone": tz.key, "updated_at": now,
            "updated_by": _actor(user), "deleted": False,
        }, on_insert={"calendar_id": self.s.shared_calendar_id, "created_at": now, "source": current["source"],
                      "created_by": {"user_id": owner.get("user_id"), "email": owner.get("email"),
                                     "name": owner.get("name")}})
        changes = []
        if new_title != current["title"]:
            changes.append(f"renamed from \"{current['title']}\"")
        if times_changed:
            changes.append(f"moved from {fmt_range(cur_s, cur_e, tz)}")
        if description is not None and description != current["description"]:
            changes.append("description updated")
        await self.repo.log_activity({"actor": _actor(user), "action": "updated", "source": source,
                                      "event_id": event_id, "title": new_title, "start": iso_utc(s),
                                      "end": iso_utc(e), "timezone": tz.key, "details": "; ".join(changes)})
        return self.normalize(raw, meta, await self._people(), user)

    async def delete(self, user: dict, event_id: str, source: str = "web") -> dict:
        current = await self.get_event(user, event_id)
        async with self._write_lock:
            await self.provider.delete_event(user, event_id)
            self._invalidate()
        now = now_utc()
        await self.repo.upsert_event_meta(event_id, {"deleted": True, "deleted_at": now, "deleted_by": _actor(user)},
                                          on_insert={"title": current["title"]})
        await self.repo.log_activity({"actor": _actor(user), "action": "deleted", "source": source,
                                      "event_id": event_id, "title": current["title"], "start": current["start"],
                                      "end": current["end"], "timezone": current["timezone"]})
        return current
