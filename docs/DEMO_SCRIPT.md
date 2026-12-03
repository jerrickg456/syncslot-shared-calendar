# Split-screen demo script (3–5 minutes)

**Layout**: Claude on the **left half**; calendar.google.com **top-right**; the SyncSlot Vercel app **bottom-right**.
On Windows: snap Claude left (`Win + ←`), then snap the two browser windows into the right quadrants (`Win + →`, then `Win + ↑ / ↓`). Record with Clipchamp, OBS or the Xbox Game Bar (`Win + Alt + R`) with the microphone on.

**Before recording**

- Both accounts are signed in to the Vercel app (User A in one browser profile, User B in another) and each has created a key on **Connect Claude**.
- Claude has the *Shared calendar* connector and the skill enabled. Use one Claude account per user, or switch the connector URL key between takes.
- Google Calendar (top-right) shows the shared calendar in week view, with the same week as the Vercel app.
- Clear the demo day of events.

| Time | On screen | Say |
|---|---|---|
| 0:00 | All three panes | "Three surfaces on one shared calendar: Claude on the left, Google Calendar top-right, and my own web app bottom-right, which has no chatbot." |
| 0:20 | Vercel (User A) | Click a 2:30 PM slot → "Architecture review", 2:30–3:30 → **Book event**. "User A books manually; it appears in Google Calendar under their name." |
| 0:45 | Claude (User B), **voice** (`Win + H`) | *"Schedule a one-hour design sync tomorrow at 2 PM IST."* Claude replies that it overlaps **User A's** Architecture review, 2:30–3:30 PM IST, and lists alternatives. |
| 1:15 | Claude, voice | *"Book option 2."* → booked. "Both calendars update within seconds; the event glows in my app and the activity feed says *via Claude*." |
| 1:45 | Claude (User A), voice | *"Move my architecture review to 4:30 PM tomorrow."* → `find_events` → `update_event` → moved. Point at both calendars. |
| 2:15 | Vercel (User B) | **New event** at 4:45 PM → the **live conflict warning** appears while typing (electric border, "Overlaps User A's booking 4:30–5:30 PM IST"). Click a suggested slot → **Book event**. "Manual conflict detection with one-click alternatives." |
| 2:50 | Vercel, back-to-back | Book 5:30–6:00 PM right after User A's event → succeeds. "Back-to-back isn't a conflict." |
| 3:05 | Google Calendar (top-right) | Drag an event directly in Google Calendar. "Edits made in Google Calendar show up in my app on the next 4-second poll." |
| 3:25 | Claude (User B), voice | *"Cancel the design sync tomorrow."* → deleted, and it disappears from both calendars. |
| 3:45 | Vercel rail | Show **People** (colour per user), **Recent changes** (web / Claude / blocked double-booking), the **Live · synced** indicator and the Refresh button. |
| 4:05 | — | "Backend: FastAPI on Vercel with Firebase Firestore, per-user Google OAuth, user-scoped API keys for MCP, 76 automated tests. Thanks!" |
