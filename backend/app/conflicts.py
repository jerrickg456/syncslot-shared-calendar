"""Pure, I/O-free conflict detection + alternative slot generation.

Rules
-----
* Intervals are half-open: [start, end). Two bookings conflict iff
  ``a.start < b.end and b.start < a.end``. Back-to-back bookings
  (14:00–15:00 and 15:00–16:00) therefore do NOT conflict.
* All comparisons happen on timezone-aware UTC instants, so 14:30 IST and
  09:00 UTC are recognised as the same moment.
* Suggestions keep the requested duration, lie inside working hours
  (default 09:00–18:00) *in the requester's time zone*, never start in the
  past, never overlap any busy event, and are spread out (no two suggestions
  overlap each other). Same-day slots are preferred; if fewer than
  ``min_count`` exist that day we look ahead up to ``lookahead_days``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .timeutil import local_day_bounds, local_midnight, round_up


@dataclass(frozen=True)
class BusyEvent:
    id: str
    title: str
    start: datetime  # aware
    end: datetime  # aware
    owner_email: str | None = None
    owner_name: str | None = None
    blocks_time: bool = True  # False for "free"/transparent or all-day events


@dataclass(frozen=True)
class Slot:
    start: datetime
    end: datetime
    same_day: bool = True


@dataclass
class ConflictResult:
    conflicts: list[BusyEvent] = field(default_factory=list)
    suggestions: list[Slot] = field(default_factory=list)

    @property
    def has_conflict(self) -> bool:
        return bool(self.conflicts)


def overlaps(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> bool:
    """Half-open interval overlap; touching boundaries are not an overlap."""
    return a_start < b_end and b_start < a_end


def validate_range(start: datetime, end: datetime) -> None:
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("start and end must be timezone-aware")
    if end <= start:
        raise ValueError("End time must be after start time")
    if end - start > timedelta(hours=24):
        raise ValueError("Events longer than 24 hours are not supported")


def find_conflicts(
    start: datetime,
    end: datetime,
    events: list[BusyEvent],
    exclude_id: str | None = None,
) -> list[BusyEvent]:
    validate_range(start, end)
    hits = [
        ev
        for ev in events
        if ev.blocks_time and ev.id != exclude_id and overlaps(start, end, ev.start, ev.end)
    ]
    return sorted(hits, key=lambda e: (e.start, e.end))


def merge_busy(events: list[BusyEvent], exclude_id: str | None = None) -> list[tuple[datetime, datetime]]:
    spans = sorted((e.start, e.end) for e in events if e.blocks_time and e.id != exclude_id)
    merged: list[list[datetime]] = []
    for s, e in spans:
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return [(s, e) for s, e in merged]


def _is_free(start: datetime, end: datetime, busy: list[tuple[datetime, datetime]]) -> bool:
    return not any(overlaps(start, end, bs, be) for bs, be in busy)


def _candidates_for_day(
    day: date,
    duration: timedelta,
    busy: list[tuple[datetime, datetime]],
    tz: ZoneInfo,
    work_start: time,
    work_end: time,
    step_minutes: int,
    not_before: datetime,
) -> list[datetime]:
    win_start, win_end = local_day_bounds(day, tz, work_start, work_end)
    if win_end - win_start < duration:
        return []
    starts: set[datetime] = set()
    cursor = win_start
    step = timedelta(minutes=step_minutes)
    while cursor + duration <= win_end:
        starts.add(cursor)
        cursor += step
    # Edge-aligned candidates: right after a busy block, or ending right as one begins.
    for bs, be in busy:
        starts.add(be)
        starts.add(bs - duration)
    return sorted(
        s
        for s in starts
        if s >= win_start and s + duration <= win_end and s >= not_before and _is_free(s, s + duration, busy)
    )


def suggest_slots(
    start: datetime,
    end: datetime,
    events: list[BusyEvent],
    tz: ZoneInfo,
    *,
    work_start: time = time(9, 0),
    work_end: time = time(18, 0),
    step_minutes: int = 15,
    count: int = 3,
    min_count: int = 2,
    lookahead_days: int = 7,
    now: datetime | None = None,
    exclude_id: str | None = None,
) -> list[Slot]:
    """Return up to `count` non-overlapping free slots of the same duration, nearest first."""
    validate_range(start, end)
    duration = end - start
    busy = merge_busy(events, exclude_id=exclude_id)
    not_before = round_up(now, step_minutes) if now else start - timedelta(days=366)
    requested_day = start.astimezone(tz).date()

    def pick(day: date, already: list[Slot], limit: int, same_day: bool) -> list[Slot]:
        cands = _candidates_for_day(day, duration, busy, tz, work_start, work_end, step_minutes, not_before)
        # Nearest to the requested start first; on ties prefer the later slot (keeps the user's
        # morning/afternoon intent) and then round times.
        cands.sort(key=lambda s: (abs((s - start).total_seconds()), s < start, s.minute % 30 != 0))
        chosen = list(already)
        out: list[Slot] = []
        for s in cands:
            e = s + duration
            if s == start:
                continue
            if any(overlaps(s, e, c.start, c.end) for c in chosen):
                continue  # keep suggestions distinct from each other
            slot = Slot(s, e, same_day)
            chosen.append(slot)
            out.append(slot)
            if len(out) >= limit:
                break
        return out

    result = pick(requested_day, [], count, True)
    day = requested_day
    for _ in range(lookahead_days):
        if len(result) >= min_count:
            break
        day = day + timedelta(days=1)
        result += pick(day, result, count - len(result), False)

    same = sorted((s for s in result if s.same_day), key=lambda s: s.start)
    later = sorted((s for s in result if not s.same_day), key=lambda s: s.start)
    return same + later


def free_slots_for_day(
    day: date,
    duration: timedelta,
    events: list[BusyEvent],
    tz: ZoneInfo,
    *,
    work_start: time = time(9, 0),
    work_end: time = time(18, 0),
    step_minutes: int = 30,
    now: datetime | None = None,
    limit: int = 12,
) -> list[Slot]:
    """All free, non-overlapping slots on `day` (used by 'when is everyone free?' queries)."""
    busy = merge_busy(events)
    not_before = round_up(now, step_minutes) if now else local_midnight(day, tz)
    cands = _candidates_for_day(day, duration, busy, tz, work_start, work_end, step_minutes, not_before)
    out: list[Slot] = []
    for s in cands:
        e = s + duration
        if out and s < out[-1].end:
            continue
        out.append(Slot(s, e, True))
        if len(out) >= limit:
            break
    return out


def analyse(
    start: datetime,
    end: datetime,
    events: list[BusyEvent],
    tz: ZoneInfo,
    *,
    exclude_id: str | None = None,
    now: datetime | None = None,
    work_start: time = time(9, 0),
    work_end: time = time(18, 0),
    step_minutes: int = 15,
    count: int = 3,
) -> ConflictResult:
    conflicts = find_conflicts(start, end, events, exclude_id=exclude_id)
    if not conflicts:
        return ConflictResult()
    suggestions = suggest_slots(
        start,
        end,
        events,
        tz,
        work_start=work_start,
        work_end=work_end,
        step_minutes=step_minutes,
        count=count,
        now=now,
        exclude_id=exclude_id,
    )
    return ConflictResult(conflicts=conflicts, suggestions=suggestions)
