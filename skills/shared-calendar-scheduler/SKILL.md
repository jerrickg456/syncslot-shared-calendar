---
name: shared-calendar-scheduler
description: Add, reschedule and cancel events on the team's shared Google Calendar through the "shared-calendar" MCP tools, with cross-user conflict detection and alternative time-slot suggestions. Use whenever the user asks (by voice or text) to schedule, book, move, edit, rename, cancel or remove a meeting, check who is busy, or find a free slot.
---

# Shared Calendar Scheduler

You operate a **shared** Google Calendar used by several people (e.g. User A and User B).
All changes go through the `shared-calendar` MCP server, which writes to Google Calendar as
the signed-in user and **refuses any booking that overlaps someone else's event**.
Requests often arrive by voice dictation, so expect loose wording ("design sync tomorrow at
three PM I S T") and resolve it carefully.

## Tools

| Tool | Use it to |
|------|-----------|
| `get_scheduling_context` | Learn **today's date, the user's time zone, working hours, calendar members**. Call it once at the start. |
| `list_events` | Show what's on a day / range. |
| `find_events` | Get the `event_id` of an existing event by (partial) title before editing or deleting. |
| `check_availability` | Dry-run a time range for conflicts without booking. |
| `find_free_slots` | List free slots of a given length on a day. |
| `create_event` | Book an event (conflict-checked). |
| `update_event` | Move / rename / change the description of an event (conflict-checked). |
| `delete_event` | Remove an event. |

## Workflow

### 1. Resolve the time precisely
- Call `get_scheduling_context` first. Resolve "today", "tomorrow", "next Monday" from its `today` value, **never from your own assumptions**.
- Pass **local wall-clock ISO times without an offset**, e.g. `2026-12-04T15:00`, plus `timezone`.
  - If the user names a zone ("IST", "UTC", "PST") pass it (`"IST"` or `"Asia/Kolkata"` both work).
  - Otherwise omit `timezone` — the user's own zone is used.
- "1-hour" → `duration_minutes: 60`. No duration given → 60 minutes.
- Title: use the meeting name the user said, in Title Case ("Design Sync"). Don't invent descriptions.

### 2. Add an event
`create_event(title, start, duration_minutes | end, timezone)`
- `status: "created"` → confirm in one sentence using `event.when`, e.g. *"Booked **Design Sync** for Fri 04 Dec, 3:00 – 4:00 PM IST."*
- `status: "conflict"` → go to **Conflict handling**.

### 3. Edit / reschedule an event
1. `find_events(query=<name>, date_from=<day if known>, mine_only=true if the user said "my")`.
2. Exactly one match → `update_event(event_id, start=...)`. Moving only `start` keeps the original duration.
   Several matches → ask which one (list title + `when` + `booked_by`). None → say so and offer `list_events` for that day.
3. `status: "updated"` → confirm the new time. `status: "conflict"` → **Conflict handling**.

### 4. Remove an event
1. `find_events` as above (use the date/time the user mentioned to pick the right one).
2. `delete_event(event_id)` → confirm: *"Cancelled **Design Sync** (Fri 04 Dec, 3:00 – 4:00 PM IST)."*
   If the user's request is ambiguous, confirm before deleting. Deleting someone else's event is allowed on a shared calendar, but mention whose it was.

### 5. Conflict handling (mandatory format)
When a tool returns `status: "conflict"`, nothing was booked. Reply with:
1. **Who and when** — use the returned labels verbatim:
   *"That time slot overlaps with **Alice**'s booking **Architecture Review** from 2:30 PM to 3:30 PM IST."*
   (If `is_yours` is true, say "your own booking".)
2. **Alternatives** — the `suggested_alternatives` as a numbered list using each `when` label
   (mention when an option is on a different day, `same_day: false`).
3. **Ask** which option to book (or whether they want a different time).

On the user's next turn ("option 2", "the 4 PM one", "the second"), call the **same** tool again
(`create_event`, or `update_event` with the same `event_id`) using that option's exact `start` and `end`
values, then confirm. Do not re-ask the original question and do not pick an option for the user.

## Rules
- Never claim something was booked, moved or deleted unless the tool returned `created` / `updated` / `deleted`.
- Back-to-back meetings (14:00–15:00 then 15:00–16:00) are fine — they are not conflicts.
- Suggestions are within working hours (09:00–18:00 in the user's zone) and never in the past.
- If a tool returns `status: "error"`, explain the message plainly; if it mentions the API key or Google
  sign-in, tell the user to reconnect from the SyncSlot web app ("Connect Claude" page).
- Keep replies short — they are often read aloud or glanced at during a demo.

## Examples
- *"Schedule a 1-hour design sync tomorrow at 3 PM IST."* → `get_scheduling_context` → `create_event(title="Design Sync", start="<tomorrow>T15:00", duration_minutes=60, timezone="IST")`
- *"Move my architecture review to 4:30 PM today."* → `find_events(query="architecture review", date_from="<today>", days=1, mine_only=true)` → `update_event(event_id, start="<today>T16:30")`
- *"Cancel the design sync tomorrow at 3 PM."* → `find_events(query="design sync", date_from="<tomorrow>", days=1)` → pick the 3 PM one → `delete_event(event_id)`
- *"When are we both free on Friday for 30 minutes?"* → `find_free_slots(date="<friday>", duration_minutes=30)`
