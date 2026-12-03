"""Timezone helpers. All instants are stored/compared as timezone-aware UTC datetimes."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Common abbreviations people (and voice dictation) use, mapped to IANA zones.
TZ_ALIASES: dict[str, str] = {
    "IST": "Asia/Kolkata",
    "UTC": "UTC",
    "GMT": "UTC",
    "Z": "UTC",
    "PST": "America/Los_Angeles",
    "PDT": "America/Los_Angeles",
    "PT": "America/Los_Angeles",
    "MST": "America/Denver",
    "MDT": "America/Denver",
    "CST": "America/Chicago",
    "CDT": "America/Chicago",
    "CT": "America/Chicago",
    "EST": "America/New_York",
    "EDT": "America/New_York",
    "ET": "America/New_York",
    "BST": "Europe/London",
    "CET": "Europe/Paris",
    "CEST": "Europe/Paris",
    "JST": "Asia/Tokyo",
    "SGT": "Asia/Singapore",
    "AEST": "Australia/Sydney",
    "AEDT": "Australia/Sydney",
    "GST": "Asia/Dubai",
}


def resolve_tz(name: str | None, default: str = "UTC") -> ZoneInfo:
    """Resolve an IANA name or common abbreviation (IST, UTC, PST...) to a ZoneInfo."""
    raw = (name or default).strip()
    key = TZ_ALIASES.get(raw.upper(), raw)
    try:
        return ZoneInfo(key)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"Unknown time zone '{name}'. Use an IANA name like 'Asia/Kolkata' or 'UTC'.") from exc


def tz_name(name: str | None, default: str = "UTC") -> str:
    return resolve_tz(name, default).key


def parse_datetime(value: str | datetime, tz: ZoneInfo) -> datetime:
    """Parse ISO-8601. Naive values are interpreted as wall-clock time in `tz`."""
    if isinstance(value, datetime):
        dt = value
    else:
        text = value.strip().replace(" ", "T", 1)
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt.astimezone(timezone.utc)


def to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        raise ValueError("naive datetime")
    return dt.astimezone(timezone.utc)


def iso_utc(dt: datetime) -> str:
    return to_utc(dt).isoformat().replace("+00:00", "Z")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def local_day_bounds(day: date, tz: ZoneInfo, start: time, end: time) -> tuple[datetime, datetime]:
    """Working-window [start, end) for `day` in `tz`, returned as UTC instants (DST-safe)."""
    s = datetime.combine(day, start, tzinfo=tz)
    e = datetime.combine(day, end, tzinfo=tz)
    return s.astimezone(timezone.utc), e.astimezone(timezone.utc)


def local_midnight(day: date, tz: ZoneInfo) -> datetime:
    return datetime.combine(day, time(0, 0), tzinfo=tz).astimezone(timezone.utc)


def fmt_local(dt: datetime, tz: ZoneInfo) -> str:
    """Human label such as 'Thu 03 Dec, 2:30 PM IST'."""
    local = dt.astimezone(tz)
    hour = local.strftime("%I").lstrip("0") or "12"
    abbrev = local.tzname() or tz.key
    return f"{local:%a %d %b}, {hour}:{local:%M} {local:%p} {abbrev}"


def fmt_range(start: datetime, end: datetime, tz: ZoneInfo) -> str:
    s, e = start.astimezone(tz), end.astimezone(tz)

    def hm(d: datetime) -> str:
        return f"{(d.strftime('%I').lstrip('0') or '12')}:{d:%M} {d:%p}"

    abbrev = s.tzname() or tz.key
    if s.date() == e.date():
        return f"{s:%a %d %b}, {hm(s)} – {hm(e)} {abbrev}"
    return f"{s:%a %d %b} {hm(s)} – {e:%a %d %b} {hm(e)} {abbrev}"


def round_up(dt: datetime, minutes: int) -> datetime:
    step = timedelta(minutes=minutes)
    base = dt.replace(second=0, microsecond=0)
    if base < dt:
        base += timedelta(minutes=1)
    remainder = (base.minute % minutes) if minutes else 0
    if remainder:
        base += step - timedelta(minutes=remainder)
    return base
