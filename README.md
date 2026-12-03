# SyncSlot: shared Google Calendar with conflict detection and a Claude MCP integration

SyncSlot lets two or more people share one Google Calendar without double-booking each other.

- **Web app (Next.js on Vercel)**: a Day/Week view of the shared calendar, colour-coded by person, with manual create, edit and delete. While you type a time it checks for conflicts live and offers alternative slots you can pick with one click. It refreshes every 4 seconds, so changes made in Google Calendar or by Claude show up on their own. It has **no AI chatbot**.
- **Backend (FastAPI on Vercel + Firebase Cloud Firestore)**: CRUD endpoints that sync with the Google Calendar API using **each user's own OAuth credentials**. A timezone-aware conflict engine names who holds a clashing slot and suggests at least two free slots within working hours. Every create, edit, delete and blocked conflict is recorded in an audit trail.
- **Claude integration (MCP + SKILL.md)**: a remote Streamable-HTTP MCP server at `/mcp` for claude.ai and the Claude desktop app, plus a local stdio bridge for `claude_desktop_config.json`. Both authenticate with **user-scoped API keys**. A `SKILL.md` workflow teaches Claude to add, edit and remove events by voice, and to handle conflicts conversationally by naming the owner, listing alternatives and booking the one the user picks.

| | URL |
|---|---|
| Web app (Vercel) | <https://syncslot-orcin.vercel.app> |
| Backend API + OpenAPI docs | <https://syncslot-api.vercel.app/docs> |
| MCP endpoint | `https://syncslot-api.vercel.app/mcp` (needs an API key) |
| Demo video (4:54) | <https://drive.google.com/file/d/1ewSy__sAkkm3T6VLuPj5MswDxQA-xvwQ/view?usp=sharing> |
| AI code evaluation & testing report | [docs/AI_REPORT.md](docs/AI_REPORT.md) |

---

## Architecture

```mermaid
flowchart LR
    subgraph Users["User A / User B"]
      B[Browser]
      C["Claude (claude.ai / Desktop)<br/>voice dictation"]
    end
    B -- "Google Sign-In (OAuth code flow)<br/>session JWT" --> API
    C -- "MCP Streamable HTTP /mcp<br/>user-scoped API key" --> API
    C -. "or stdio bridge<br/>(mcp-server/server.py)" .-> API
    subgraph Vercel["FastAPI on Vercel Functions (Fluid compute)"]
      API[REST API + /mcp] --> SVC[EventService<br/>conflict engine]
    end
    SVC -- "Calendar API v3<br/>as the acting user" --> GC[(Shared Google Calendar)]
    SVC -- "users, API keys, event metadata,<br/>conflict logs, activity" --> DB[(Firebase Cloud Firestore)]
    B -- "polls GET /events every 4s" --> API
```

**Single source of truth**: Google Calendar holds the events. Firestore holds who created or edited what (and from where: web, Claude or Google Calendar), the hashed API keys, the encrypted Google refresh tokens, the conflict logs and the activity feed. The web UI and both MCP transports call the **same `EventService`**, so attribution, conflict rules and logging are identical whichever way a change comes in.

### Conflict rules ([backend/app/conflicts.py](backend/app/conflicts.py))

- Intervals are half-open `[start, end)`. Two events conflict iff `a.start < b.end && b.start < a.end`, so **back-to-back bookings (14:00–15:00 and 15:00–16:00) do not conflict**.
- Everything is compared as timezone-aware UTC instants: 14:00 IST and 08:30 UTC are the same moment. Naive inputs are read as wall-clock time in the zone given (`IST`, `UTC`, `PST`… or any IANA name).
- Checked against **every** event on the shared calendar, including ones made directly in calendar.google.com. All-day and "free" (transparent) events don't block time.
- On a conflict the API returns **409** with the conflicting bookings (title, owner, time range) and **at least 2 alternative slots** of the same length:
  - inside working hours (default **09:00–18:00 in the requester's time zone**, DST-safe, configurable);
  - on the same day first, ordered by closeness to the requested time and kept apart from each other, then falling forward to later days if the day is full;
  - never in the past;
  - including edge-aligned slots that start exactly when a busy block ends.
- **Race safety**: check-and-write is serialised inside the process. After each insert, a verification read rolls the booking back if a rival overlapping event (for example one created in Google Calendar at the same moment) got there first.

---

## Repository layout

```
backend/                 FastAPI service (REST + remote MCP)
  app/conflicts.py       pure conflict + slot-suggestion engine
  app/services.py        EventService: Google sync, attribution, audit, race guard
  app/google_calendar.py Calendar API client (per-user OAuth, refresh, retries) + in-memory fake
  app/mcp_server.py      MCP tools + API-key guard for /mcp
  app/routers/           auth (Google Sign-In), events, api-keys/activity
  app/firestore_repo.py  Firestore persistence (users, keys, event metadata, logs)
  index.py               Vercel entrypoint
  tests/                 77 tests: engine, API, MCP, Google client, OAuth flow, Firestore (emulator)
frontend/                Next.js 16 + Tailwind 4 + React Bits (Vercel)
mcp-server/              stdio MCP bridge for Claude Desktop (calls the REST API with your key)
skills/shared-calendar-scheduler/SKILL.md   Claude skill (workflow guide)
docs/AI_REPORT.md        AI code evaluation & testing report
docs/DEMO_SCRIPT.md      split-screen video walkthrough script
```

---

## Setup

### 1. Google Cloud project (free, no billing account)

1. Create a project at <https://console.cloud.google.com>.
2. **APIs & Services → Library → Google Calendar API → Enable**.
3. **Google Auth Platform → Branding**: set the app name and support email. **Audience**: set *External*, then under **Test users** add both Google accounts (User A and User B).
4. **Data Access → Add scopes**: `openid`, `email`, `profile`, `https://www.googleapis.com/auth/calendar.events` and `https://www.googleapis.com/auth/calendar.readonly`.
5. **Clients → Create client → Web application**:
   - Authorized redirect URIs: `http://localhost:8000/auth/google/callback` and `https://<your-backend>/auth/google/callback`
   - Copy the **Client ID** and **Client secret**.

### 2. Shared calendar

1. As **User A**, in calendar.google.com: **Other calendars → + → Create new calendar** (e.g. "Team Shared").
2. Open its settings, then **Share with specific people → add User B → "Make changes to events"**.
3. Under **Integrate calendar**, copy the **Calendar ID** (`…@group.calendar.google.com`) into `SHARED_CALENDAR_ID`.

### 3. Firebase Cloud Firestore (free Spark plan)

1. At <https://console.firebase.google.com> add a project (you can pick the Google Cloud project from step 1).
2. **Build → Firestore Database → Create database** (production mode; any location). The backend uses the Admin SDK credentials, so client security rules stay locked.
3. **Project settings → Service accounts → Generate new private key**. Put the JSON on one line (or base64-encode it) into `FIREBASE_SERVICE_ACCOUNT_JSON`. Never commit the file; `*firebase-adminsdk*.json` is git-ignored.

Collections: `users`, `api_keys`, `event_meta`, `conflict_logs`, `activity`. Every query is a single-field filter or sort, so no composite indexes are needed. MongoDB Atlas still works as an alternative (`MONGODB_URI`).

### 4. Run locally

```bash
# backend
cd backend
python -m venv .venv && .venv/Scripts/activate        # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env                                   # fill in the values from steps 1-3
python -c "import secrets; print(secrets.token_urlsafe(48))"                                  # -> JWT_SECRET
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"    # -> TOKEN_ENCRYPTION_KEY
uvicorn app.main:app --reload --port 8000
pytest -q                                              # Firestore tests need the emulator, see below

# frontend
cd ../frontend
npm install
echo NEXT_PUBLIC_API_URL=http://localhost:8000 > .env.local
npm run dev                                            # http://localhost:3000
```

**Firestore tests**: `firebase emulators:start --only firestore --project demo-syncslot`, then run `pytest` with `FIRESTORE_EMULATOR_HOST=127.0.0.1:8080` (they skip without it).

**Offline mode (no Google or database needed)**: start the backend with `CALENDAR_BACKEND=memory ALLOW_DEV_LOGIN=true` and the frontend with `NEXT_PUBLIC_DEV_LOGIN=true`. The landing page then shows "Continue as Alice / Bob" buttons backed by an in-memory calendar. Dev login is refused in production.

### 5. Deploy

**Backend → Vercel Functions** (Python runtime, Fluid compute: instances are reused and kept warm, so there is no per-request cold start):

1. New Vercel project from this repo with **root directory `backend`**. [backend/vercel.json](backend/vercel.json) pins the function to `bom1` (Mumbai), next to the Firestore database, so each request avoids cross-region round trips. Vercel auto-detects the FastAPI `app` in [backend/index.py](backend/index.py); [backend/.vercelignore](backend/.vercelignore) keeps tests and venvs out of the bundle.
2. Environment variables: everything in [backend/.env.example](backend/.env.example), with `ENVIRONMENT=production`, `FRONTEND_URL=https://<your-app>.vercel.app` and `GOOGLE_REDIRECT_URI=https://<your-backend>.vercel.app/auth/google/callback`.
3. Deploy. The health check is `GET /health`.

In production the service refuses to start without a strong `JWT_SECRET`, a `TOKEN_ENCRYPTION_KEY` and a database (`FIREBASE_SERVICE_ACCOUNT_JSON`), and it refuses `ALLOW_DEV_LOGIN`. A [Dockerfile](backend/Dockerfile) and [railway.json](backend/railway.json) are included if you prefer an always-on container (Railway or Cloud Run).

**Frontend → Vercel**: Import the repo with **root directory `frontend`** (framework: Next.js), set `NEXT_PUBLIC_API_URL=https://<your-backend>`, and deploy.

---

## Connecting Claude

Each user signs in to the web app, opens **Connect Claude** and clicks **Create key**. The page shows a ready-to-paste connector URL and a Desktop config. Keys are `ssk_…`; only their SHA-256 hash is stored, and they can be revoked at any time.

**Option 1: remote connector (claude.ai or the Claude desktop app)**
Settings → Connectors → *Add custom connector* → URL `https://<your-backend>/mcp?key=ssk_…`

**Option 2: local stdio server (`claude_desktop_config.json`)**
```bash
cd mcp-server && python -m venv .venv && .venv/Scripts/pip install -r requirements.txt
```
```json
{
  "mcpServers": {
    "shared-calendar": {
      "command": "C:\\path\\to\\mcp-server\\.venv\\Scripts\\python.exe",
      "args": ["C:\\path\\to\\mcp-server\\server.py"],
      "env": { "SYNCSLOT_API_URL": "https://<your-backend>", "SYNCSLOT_API_KEY": "ssk_…" }
    }
  }
}
```
The key lives only in the local config (an environment variable for the process), never in Git.

**Skill**: upload [skills/shared-calendar-scheduler](skills/shared-calendar-scheduler/SKILL.md) as a zip under Settings → Capabilities → Skills. The web app also serves it at `/shared-calendar-scheduler.zip`.

**MCP tools**

| Tool | Purpose |
|---|---|
| `get_scheduling_context` | today/tomorrow, the user's time zone, working hours, calendar members (resolves "tomorrow at 3 PM") |
| `list_events` / `find_events` | read the calendar; find an event's id by title (`mine_only` for "my …") |
| `check_availability` / `find_free_slots` | dry-run a slot; list free slots for a day |
| `create_event` / `update_event` | conflict-checked writes; return `status: "conflict"` with owner, range and `suggested_alternatives` |
| `delete_event` | remove an event |

**Voice**: Windows Voice Typing (`Win + H`) or macOS Dictation in Claude's message box, or the Claude app's mic. For example:
*"Schedule a 1-hour design sync tomorrow at 3 PM IST"*, *"Move my architecture review to 4:30 PM today"*, *"Cancel the design sync tomorrow at 3 PM"*.

---

## REST API

Interactive docs are at `/docs`. All endpoints need `Authorization: Bearer <session JWT or ssk_ API key>`.

| Method | Path | Notes |
|---|---|---|
| GET | `/events?start&end&tz` | events with `owner`, `updated_by`, `source`, `is_mine` |
| POST | `/events` | `{title, start, end \| duration_minutes, timezone, description}` → 201, or **409** with conflicts and suggestions |
| PATCH | `/events/{id}` | partial update; moving only `start` keeps the duration; 409 on conflict |
| DELETE | `/events/{id}` | 204 |
| POST | `/events/check` | dry-run conflict check (powers the live warning in the form) |
| GET | `/slots?date&duration_minutes&tz` | free slots within working hours |
| GET/POST/DELETE | `/api-keys` | user-scoped keys for MCP |
| GET | `/activity`, `/conflicts` | audit trail and conflict log (Firestore) |
| GET | `/me`, `/users`, `/calendar`, `/health` | profile, members and colours, calendar info and embed link, health |

Example 409:

```json
{
  "conflict": true,
  "message": "That time slot overlaps with Alice's booking \"Architecture review\" (Thu 10 Dec, 2:30 PM – 3:30 PM IST).",
  "conflicts": [{"title": "Architecture review", "owner": {"name": "Alice", "email": "alice@…"}, "label": "Thu 10 Dec, 2:30 PM – 3:30 PM IST"}],
  "suggestions": [
    {"label": "Thu 10 Dec, 1:30 PM – 2:30 PM IST", "start": "2026-12-10T08:00:00Z", "end": "2026-12-10T09:00:00Z", "same_day": true},
    {"label": "Thu 10 Dec, 3:30 PM – 4:30 PM IST", "start": "2026-12-10T10:00:00Z", "end": "2026-12-10T11:00:00Z", "same_day": true}
  ]
}
```

---

## Security

- **No shared passwords.** Each person signs in with Google (authorization-code flow, `access_type=offline`). The OAuth `state` is a signed, 10-minute JWT bound to an HttpOnly nonce cookie (CSRF protection), and the session token reaches the browser in the URL **fragment**, so it never appears in server logs.
- Google refresh tokens are **Fernet-encrypted at rest**. Access tokens are cached in memory only, refreshed under a per-user lock, and rotated refresh tokens are persisted.
- MCP auth uses per-user API keys (SHA-256 hashed, revocable, last-used tracking). Web session JWTs are rejected on `/mcp`.
- All secrets come from environment variables. `.env` is git-ignored, and production startup fails fast on weak or missing secrets.
- CORS is restricted to the configured frontend origin. Writes use `sendUpdates=none`, so the demo never emails invites.

## Reviewer demo access

No Gmail passwords are shared, ever. Access to the live app is limited to approved Google accounts: right now the two demo accounts, User A (calendar owner) and User B (editor). The **demo video** (link in the table at the top) shows the multi-user behaviour. Two users' screens sync side by side, and a cross-user conflict warning appears with suggested slots (recorded on a local copy with two demo users). Claude books an event through MCP on the live site, and the web app updates. The two real accounts were also tested end to end on production; see the live-run notes in [docs/AI_REPORT.md](docs/AI_REPORT.md).

There are three ways to inspect it yourself:

**1. Shared calendar preview (no sign-in).** The shared calendar is published read-only:

- <https://calendar.google.com/calendar/embed?src=fc875ebde10d2756dec9abfe2c5c5e31818cbcc7a8331c5c7d7cf0f6fa637fa0%40group.calendar.google.com&ctz=Asia%2FKolkata>

Events created in the web app or through Claude appear here within seconds. It is a view of the same Google Calendar the app writes to.

**2. Use the live web app with your own Google account (OAuth test-user onboarding).**

1. Email the repository owner the Google address you'd like to use.
2. The owner adds it under *Google Auth Platform → Audience → Test users*, and shares the calendar with it (*Make changes to events*). This takes about a minute.
3. Open <https://syncslot-orcin.vercel.app> and click **Sign in with Google**. Google shows "Google hasn't verified this app", because the app is in testing mode; click **Continue**, then tick the calendar permissions.
4. Book an event, then try an overlapping time to see the conflict warning and suggested slots. To try Claude, open **Connect Claude** in the bottom dock, create a key, and add the connector URL in Claude.

Accounts that haven't been approved are blocked by Google with "Access blocked … can only be accessed by developer-approved testers". That's the expected behaviour, not a bug. In testing mode, Google ends sign-ins after 7 days, so sign in again if you are asked to.

**3. Run it locally with no Google account.** Start the backend with `CALENDAR_BACKEND=memory ALLOW_DEV_LOGIN=true` and the frontend with `NEXT_PUBLIC_DEV_LOGIN=true` (see [Run locally](#4-run-locally)). Two "Continue as …" buttons let you play both users against an in-memory calendar in two browser windows.

The REST API is documented at <https://syncslot-api.vercel.app/docs>; every endpoint except `/health` needs a session or API key.

## Known limitations

- Recurring events are expanded (`singleEvents=true`) and treated as individual instances; editing applies to that single instance.
- Freshness comes from 4-second polling plus a 2-second server cache, not Google push notifications (which need a verified public webhook domain).
- The in-process write lock covers one function instance; across concurrent Vercel instances the post-write verification still catches races, but a Firestore-transaction lease would be the next step.
