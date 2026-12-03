"""Unit tests for the pure conflict-detection + slot-suggestion engine."""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.conflicts import (
    BusyEvent,
    analyse,
    find_conflicts,
    free_slots_for_day,
    merge_busy,
    overlaps,
    suggest_slots,
    validate_range,
)

IST = ZoneInfo("Asia/Kolkata")
UTC = timezone.utc
NY = ZoneInfo("America/New_York")


def at(h, m=0, d=date(2030, 3, 14), tz=IST):
    return datetime.combine(d, time(h, m), tzinfo=tz)


def ev(id_, s, e, owner="User A", blocks=True):
    return BusyEvent(id=id_, title=id_, start=s, end=e, owner_email=f"{owner}@x.com", owner_name=owner,
                     blocks_time=blocks)


# ----------------------------------------------------------------- overlap rules


def test_spec_example_user_b_overlaps_user_a():
    """User B tries 2:00-3:00 PM while User A holds 2:30-3:30 PM -> conflict naming User A."""
    a = ev("a", at(14, 30), at(15, 30), owner="User A")
    hits = find_conflicts(at(14), at(15), [a])
    assert [h.owner_name for h in hits] == ["User A"]


@pytest.mark.parametrize("s,e", [((13, 0), (14, 0)), ((15, 0), (16, 0))])
def test_back_to_back_is_not_a_conflict(s, e):
    existing = ev("x", at(14), at(15))
    assert find_conflicts(at(*s), at(*e), [existing]) == []


@pytest.mark.parametrize(
    "s,e",
    [((14, 0), (15, 0)), ((13, 0), (16, 0)), ((14, 15), (14, 45)), ((13, 30), (14, 1)), ((14, 59), (15, 30))],
)
def test_overlap_variants(s, e):
    existing = ev("x", at(14), at(15))
    assert len(find_conflicts(at(*s), at(*e), [existing])) == 1


def test_overlap_is_symmetric_and_half_open():
    assert overlaps(at(9), at(10), at(9, 30), at(11))
    assert overlaps(at(9, 30), at(11), at(9), at(10))
    assert not overlaps(at(9), at(10), at(10), at(11))


def test_timezone_aware_conflict_ist_vs_utc():
    # 14:00-15:00 IST == 08:30-09:30 UTC
    utc_booking = ev("utc", datetime(2030, 3, 14, 8, 30, tzinfo=UTC), datetime(2030, 3, 14, 9, 30, tzinfo=UTC))
    assert len(find_conflicts(at(14), at(15), [utc_booking])) == 1


def test_timezone_back_to_back_across_zones():
    # 14:00-15:00 IST ends exactly when 09:30 UTC starts -> no conflict
    utc_booking = ev("utc", datetime(2030, 3, 14, 9, 30, tzinfo=UTC), datetime(2030, 3, 14, 10, 30, tzinfo=UTC))
    assert find_conflicts(at(14), at(15), [utc_booking]) == []


def test_editing_event_does_not_conflict_with_itself():
    mine = ev("mine", at(10), at(11))
    assert find_conflicts(at(10, 30), at(11, 30), [mine], exclude_id="mine") == []


def test_free_and_all_day_events_do_not_block():
    allday = ev("allday", at(0), at(0, d=date(2030, 3, 15)), blocks=False)
    assert find_conflicts(at(10), at(11), [allday]) == []


def test_conflicts_sorted_by_start():
    evs = [ev("late", at(15), at(16)), ev("early", at(13), at(14, 30))]
    assert [c.id for c in find_conflicts(at(14), at(15, 30), evs)] == ["early", "late"]


@pytest.mark.parametrize(
    "s,e,msg",
    [
        (at(10), at(10), "after"),
        (at(11), at(10), "after"),
        (at(10), at(10) + timedelta(hours=25), "24 hours"),
        (datetime(2030, 1, 1, 10), datetime(2030, 1, 1, 11), "timezone-aware"),
    ],
)
def test_validate_range_rejects_bad_input(s, e, msg):
    with pytest.raises(ValueError, match=msg):
        validate_range(s, e)


def test_merge_busy_merges_overlapping_and_touching():
    merged = merge_busy([ev("a", at(9), at(10)), ev("b", at(10), at(11)), ev("c", at(10, 30), at(12)),
                         ev("d", at(14), at(15))])
    assert merged == [(at(9), at(12)), (at(14), at(15))]


# ----------------------------------------------------------------- suggestions


def _assert_valid(slots, busy, duration, tz=IST, day=date(2030, 3, 14)):
    for s in slots:
        assert s.end - s.start == duration
        ls, le = s.start.astimezone(tz), s.end.astimezone(tz)
        assert ls.time() >= time(9, 0) and (le.time() <= time(18, 0) or le.time() == time(0))
        assert all(not overlaps(s.start, s.end, b.start, b.end) for b in busy)
        if s.same_day:
            assert ls.date() == day
    for i, a in enumerate(slots):
        for b in slots[i + 1:]:
            assert not overlaps(a.start, a.end, b.start, b.end), "suggestions must not overlap each other"


def test_spec_example_returns_at_least_two_same_day_alternatives():
    busy = [ev("a", at(14, 30), at(15, 30))]
    slots = suggest_slots(at(14), at(15), busy, IST)
    assert len(slots) >= 2
    assert all(s.same_day for s in slots)
    _assert_valid(slots, busy, timedelta(hours=1))
    # nearest alternatives are just before and right after User A's booking
    labels = {(s.start.astimezone(IST).time(), s.end.astimezone(IST).time()) for s in slots}
    assert (time(13, 30), time(14, 30)) in labels
    assert (time(15, 30), time(16, 30)) in labels


def test_suggestions_respect_busy_day_and_working_hours():
    busy = [ev("a", at(9), at(12)), ev("b", at(12, 30), at(16)), ev("c", at(16, 30), at(17, 30))]
    slots = suggest_slots(at(10), at(10, 30), busy, IST)
    _assert_valid(slots, busy, timedelta(minutes=30))
    starts = sorted(s.start.astimezone(IST).time() for s in slots if s.same_day)
    assert starts == [time(12, 0), time(16, 0), time(17, 30)]


def test_edge_aligned_suggestion_for_off_grid_busy_end():
    busy = [ev("a", at(9), at(14, 50))]
    slots = suggest_slots(at(14), at(15), busy, IST)
    assert slots[0].start.astimezone(IST).time() == time(14, 50)


def test_suggestions_never_in_the_past():
    busy = [ev("a", at(14, 30), at(15, 30))]
    now = at(13, 40).astimezone(UTC)
    slots = suggest_slots(at(14), at(15), busy, IST, now=now)
    assert slots and all(s.start >= now for s in slots)
    _assert_valid(slots, busy, timedelta(hours=1))


def test_fully_booked_day_falls_back_to_next_days():
    busy = [ev("all", at(9), at(18))]
    slots = suggest_slots(at(10), at(11), busy, IST)
    assert len(slots) >= 2
    assert all(not s.same_day for s in slots)
    assert all(s.start.astimezone(IST).date() > date(2030, 3, 14) for s in slots)


def test_partial_day_mixes_same_day_then_next_day():
    busy = [ev("a", at(9), at(17))]
    slots = suggest_slots(at(10), at(11), busy, IST, count=3)
    same = [s for s in slots if s.same_day]
    assert [s.start.astimezone(IST).time() for s in same] == [time(17, 0)]
    assert len(slots) >= 2 and not slots[-1].same_day


def test_duration_longer_than_working_day_yields_nothing():
    assert suggest_slots(at(8), at(19, 30), [ev("a", at(9), at(10))], IST) == []


def test_working_hours_follow_requester_timezone_and_dst():
    # 2030-03-10 is the US spring-forward day; working hours must still be 09:00-18:00 local.
    d = date(2030, 3, 10)
    busy = [BusyEvent("b", "b", datetime.combine(d, time(9), NY), datetime.combine(d, time(17), NY))]
    slots = suggest_slots(datetime.combine(d, time(10), NY), datetime.combine(d, time(11), NY), busy, NY)
    same = [s for s in slots if s.same_day]
    assert same and same[0].start.astimezone(NY).time() == time(17, 0)
    assert same[0].end.astimezone(NY).time() == time(18, 0)


def test_excluded_event_is_ignored_when_suggesting():
    busy = [ev("self", at(10), at(11)), ev("other", at(11), at(12))]
    with_self = suggest_slots(at(11, 30), at(12, 30), busy, IST, exclude_id="self", count=3)
    without = suggest_slots(at(11, 30), at(12, 30), busy, IST, count=3)
    assert any(s.start.astimezone(IST).time() == time(10, 0) for s in with_self)
    assert not any(s.start.astimezone(IST).time() == time(10, 0) for s in without)


def test_custom_work_hours():
    busy = [ev("a", at(10), at(11))]
    slots = suggest_slots(at(10), at(11), busy, IST, work_start=time(10), work_end=time(12), count=3)
    assert [s.start.astimezone(IST).time() for s in slots if s.same_day] == [time(11)]


# ----------------------------------------------------------------- analyse / free slots


def test_analyse_no_conflict_has_no_suggestions():
    res = analyse(at(10), at(11), [ev("a", at(11), at(12))], IST)
    assert not res.has_conflict and res.suggestions == []


def test_analyse_conflict_has_suggestions():
    res = analyse(at(14), at(15), [ev("a", at(14, 30), at(15, 30))], IST)
    assert res.has_conflict and len(res.suggestions) >= 2


def test_free_slots_for_day_lists_gaps():
    busy = [ev("a", at(9), at(10)), ev("b", at(11), at(17))]
    slots = free_slots_for_day(date(2030, 3, 14), timedelta(hours=1), busy, IST)
    assert [(s.start.astimezone(IST).time(), s.end.astimezone(IST).time()) for s in slots] == [
        (time(10), time(11)), (time(17), time(18))]
