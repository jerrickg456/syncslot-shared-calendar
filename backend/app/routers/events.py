"""Event CRUD (synchronised with the shared Google Calendar) + conflict checks + free slots."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse

from ..deps import Container, current_user, get_container, request_source
from ..schemas import ConflictCheck, EventCreate, EventUpdate
from ..services import ConflictError
from ..timeutil import local_midnight, parse_datetime, resolve_tz

router = APIRouter(tags=["events"])

CONFLICT_DOC = {409: {"description": "Overlaps an existing booking. Body lists who holds the slot and "
                                     "alternative free slots."}}


def _conflict_response(exc: ConflictError) -> JSONResponse:
    return JSONResponse(status_code=409, content=exc.payload)


@router.get("/events", summary="List events on the shared calendar")
async def list_events(
    request: Request,
    start: str | None = Query(None, description="ISO start (default: today 00:00 in tz)"),
    end: str | None = Query(None, description="ISO end (default: start + 7 days)"),
    tz: str | None = Query(None, description="Zone used for naive start/end"),
    user: dict = Depends(current_user),
    c: Container = Depends(get_container),
):
    zone = c.service.user_tz(user, tz)
    try:
        s = parse_datetime(start, zone) if start else local_midnight(datetime.now(zone).date(), zone)
        e = parse_datetime(end, zone) if end else s + timedelta(days=7)
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "invalid_range", "message": str(exc)}) from exc
    events = await c.service.list_events(user, s, e)
    return {"events": events, "range": {"start": s.isoformat(), "end": e.isoformat()},
            "revision": c.service.revision, "calendar_id": c.settings.shared_calendar_id}


@router.get("/events/{event_id}", summary="Get one event")
async def get_event(event_id: str, user: dict = Depends(current_user), c: Container = Depends(get_container)):
    return await c.service.get_event(user, event_id)


@router.post("/events", status_code=201, responses=CONFLICT_DOC, summary="Create an event (conflict-checked)")
async def create_event(body: EventCreate, request: Request, user: dict = Depends(current_user),
                       c: Container = Depends(get_container)):
    try:
        return await c.service.create(user, **body.model_dump(), source=request_source(request))
    except ConflictError as exc:
        return _conflict_response(exc)


@router.patch("/events/{event_id}", responses=CONFLICT_DOC, summary="Edit / reschedule an event (conflict-checked)")
async def update_event(event_id: str, body: EventUpdate, request: Request, user: dict = Depends(current_user),
                       c: Container = Depends(get_container)):
    try:
        return await c.service.update(user, event_id, **body.model_dump(exclude_unset=True),
                                      source=request_source(request))
    except ConflictError as exc:
        return _conflict_response(exc)


@router.delete("/events/{event_id}", status_code=204, summary="Delete an event")
async def delete_event(event_id: str, request: Request, user: dict = Depends(current_user),
                       c: Container = Depends(get_container)):
    await c.service.delete(user, event_id, source=request_source(request))
    return Response(status_code=204)


@router.post("/events/check", summary="Dry-run conflict check (used for live warnings while typing)")
async def check(body: ConflictCheck, user: dict = Depends(current_user), c: Container = Depends(get_container)):
    return await c.service.check(user, start=body.start, end=body.end, duration_minutes=body.duration_minutes,
                                 timezone=body.timezone, exclude_event_id=body.exclude_event_id,
                                 title=body.title or "New event")


@router.get("/slots", summary="Free slots for a day within working hours")
async def slots(
    day: str | None = Query(None, alias="date", description="YYYY-MM-DD (default today in tz)"),
    duration_minutes: int = Query(60, ge=5, le=600),
    tz: str | None = None,
    user: dict = Depends(current_user),
    c: Container = Depends(get_container),
):
    zone = c.service.user_tz(user, tz)
    try:
        d = date.fromisoformat(day) if day else datetime.now(zone).date()
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "invalid_date", "message": "date must be YYYY-MM-DD"}) from exc
    return await c.service.free_slots(user, d, duration_minutes, zone.key)


@router.get("/calendar", summary="Shared calendar info (+ public embed link for reviewers)")
async def calendar_info(user: dict = Depends(current_user), c: Container = Depends(get_container)):
    info = await c.provider.calendar_info(user)
    from urllib.parse import quote

    cid = c.settings.shared_calendar_id or info.get("id") or ""
    tzq = quote(resolve_tz(user.get("timezone") or c.settings.default_timezone).key, safe="")
    return {**info, "embed_url": f"https://calendar.google.com/calendar/embed?src={quote(cid, safe='')}&ctz={tzq}",
            "working_hours": {"start": c.settings.work_day_start, "end": c.settings.work_day_end},
            "default_timezone": c.settings.default_timezone}
