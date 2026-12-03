# AI Code Evaluation & Testing Report

## 1. AI assistants used and how they were prompted

| Tool | Used for |
|---|---|
| **Claude Code** (Claude Opus, VS Code extension) | Primary pair-programmer: read the assessment PDF, proposed the architecture, wrote the backend, conflict engine, MCP server, SKILL.md, frontend and tests, ran the tests and builds, and did visual QA through headless-browser screenshots. |
| **React Bits** registry (via the `shadcn` CLI) | Vendored UI components: Threads, BlurText, RotatingText, Magnet, StarBorder, GlareHover, ElectricBorder, SpotlightCard, ShinyText, CountUp, AnimatedList, Dock, ClickSpark, Stepper, DecryptedText. |
| **Kokoro TTS**, **ffmpeg**, **Playwright** | Demo video: Claude Code wrote the narration, generated the voice with Kokoro (`af_heart`), recorded the web walkthrough with Playwright, timed subtitles from Kokoro's word timestamps, and assembled everything with ffmpeg. |

**Prompting approach**

1. **Spec first.** The whole PDF was given as the requirement, with an instruction to cover every rubric line. The assistant turned it into a checklist (CRUD + Google sync, timezone overlap rules, ≥2 suggestions, polling, no chatbot, MCP + SKILL.md, bearer auth, report, video) and that checklist drove the work.
2. **Layer by layer, verified before moving on.** Pure conflict engine → service → REST → MCP → stdio bridge → UI. Each layer was exercised (pytest, a real MCP client over stdio, `next build`) before the next was started.
3. **Read the installed library, not memory.** When `mcp` resolved to **v2.3** and Next.js to **16.5**, both newer than the assistant's defaults, it was told to read the installed SDK source and the bundled Next.js upgrade docs instead of assuming the v1 / Next 14 APIs. This caught several breaking changes (below).
4. **Look at the result.** UI work was reviewed from Playwright screenshots (desktop, conflict modal, connect page, 390 px mobile), and fixes were made from what the screenshots showed, not from the code alone.

## 2. Bugs and edge cases in AI-generated code, and how they were fixed

*How found*: **test** = a failing automated test · **build** = compiler, linter or build error · **screenshot** = visual QA · **review** = caught while reviewing generated code or the installed SDK source, before it shipped (pre-empted rather than observed in a run).

| # | Area | Problem | Fix | How found |
|---|---|---|---|---|
| 1 | Timezones | An unknown zone (`"Mars/Olympus"`) raised a bare `ValueError` inside the service and produced an **HTTP 500**. Caught by `test_validation_errors`. | `EventService.user_tz` converts it to a `ValidationError` → **422** with a readable message. | test |
| 2 | Timezones | `free_slots_for_day` used `datetime.min.replace(tzinfo=IST)` as a "no lower bound" sentinel. Converting that to UTC **overflows** for any zone east of UTC. | Use the local midnight of the requested day as the lower bound. | review |
| 3 | Timezones / DST | Naively computing working hours as `utc_midnight + 9h` would drift on DST-change days and for non-UTC users. | `local_day_bounds()` builds 09:00 and 18:00 as wall-clock times in the requester's `ZoneInfo`, then converts. Covered by `test_working_hours_follow_requester_timezone_and_dst` (US spring-forward day). | review |
| 4 | Timezones (frontend) | Browsers report the legacy IANA name **`Asia/Calcutta`**, so the zone picker showed it and IST users got a duplicate entry. Spotted in a screenshot. | `canonicalZone()` maps legacy aliases (Calcutta → Kolkata, Saigon, Katmandu) and de-duplicates the zone list. | screenshot |
| 5 | Conflict logic | Editing an event to a slightly different time conflicted **with itself**. | `exclude_id` is passed through `find_conflicts`, `merge_busy` and the suggestion search. Tests: `test_editing_event_does_not_conflict_with_itself`, `test_excluded_event_is_ignored_when_suggesting`. | review |
| 6 | Conflict logic | Picking simply the nearest free starts yields three near-identical slots (13:30, 13:15, 13:00), which is useless to a user. | Greedy selection ordered by distance from the requested time, skipping candidates that overlap an already-chosen suggestion. Edge-aligned candidates (starting right as a busy block ends, even off the 15-minute grid) are added. | review |
| 7 | Conflict logic | Suggestions could be in the **past** when booking for later today. | `not_before = round_up(now)`; if the rest of the day is full, search falls forward to the next days (`same_day: false`). | review |
| 8 | Test bug (AI) | A generated test expected 10:30–11:30 as a suggestion, but that overlaps an 11:00 event. The test was wrong, not the engine. | Rewrote the assertion to compare suggestions with and without `exclude_id` (10:00 only appears when the edited event is excluded). | test |
| 9 | Sync race | Two users booking overlapping slots at the same instant could both pass the check and both get written. | Check-and-write is serialised with an `asyncio.Lock`. After the insert, a verification read rolls the booking back if an earlier-created overlapping event exists (covers writes made directly in Google Calendar or by another replica). Test: `test_concurrent_overlapping_creates_only_one_wins`. | review |
| 10 | OAuth refresh | Google only returns a `refresh_token` on first consent, so a second sign-in would leave the MCP path with no way to act for the user. | `access_type=offline&prompt=consent`. The refresh token is Fernet-encrypted at rest, refreshed under a per-user lock (no stampede from 4-second polling), rotated tokens are persisted, and `invalid_grant` maps to `google_reauth_required` (401) with a re-sign-in message. Tests in `test_google_provider.py`. | review |
| 11 | OAuth refresh | An expired cached access token produced a 401 from the Calendar API, which surfaced as an error. | `_request` force-refreshes once on 401 and retries 429/5xx with backoff. Test: `test_stale_access_token_is_refreshed_and_retried`. | review |
| 12 | Google API | `PATCH` with `extendedProperties.private` could replace the map and drop the original owner's keys when User B edited User A's event. | The patch body always re-sends the owner keys and adds `ss_updated_by`. Ownership in the database is written only on insert (Firestore: `on_insert` fields are applied only when the document doesn't exist yet), so it's never overwritten. Test: `test_other_user_can_edit_but_ownership_is_kept`. | review |
| 13 | Google API | The shared calendar ID contains `#` and `@`; unencoded, `#` truncates the URL. | `quote(calendar_id, safe="")`. Test: `test_calendar_id_is_url_encoded`. | review |
| 14 | MCP SDK v2 | Generated code imported `mcp.server.fastmcp.FastMCP`, which **was removed in mcp 2.x**, and used camelCase `ToolAnnotations(readOnlyHint=…)`. | Migrated to `mcp.server.mcpserver.MCPServer` and snake_case fields after reading the installed SDK. | review |
| 15 | MCP SDK v2 | `streamable_http_app()` auto-enables DNS-rebinding protection for `host=127.0.0.1`, which would reject the production `Host` header (`syncslot-api.vercel.app`) with 421. | Build the app with `host="0.0.0.0"`. The endpoint is instead protected by mandatory per-user API keys. | review |
| 16 | MCP mounting | Mounting the MCP Starlette app at `/mcp` gives a 307 redirect to `/mcp/`, which some connectors don't follow. A `contextvar` set in middleware also doesn't reach tool handlers, because stateless sessions run in the session manager's task group. | Register the MCP ASGI endpoint on the exact `/mcp` route. The auth middleware stores the resolved user in `scope["state"]`, and tools read it from `ctx.request_context.request.state`. | review |
| 17 | Next.js 16 | The production build failed: *"Route /calendar encountered the unstable value `Date.now()` in a Client Component"* (new prerender rule). | The calendar and connect screens load with `next/dynamic(..., { ssr: false })`; they depend on the user token and the clock anyway. | build |
| 18 | React 19 lint | `react-hooks/purity` flagged `Date.now()` during render in the "synced Ns ago" label. | The current time lives in state, updated by an interval. | build |
| 19 | UX | The user-colour palette included coral red, the same hue as the conflict signal, so a person's events looked like errors. Found in a screenshot. | Red is removed from `USER_COLORS`; red is reserved for conflicts. | screenshot |
| 20 | UX | The React Bits AnimatedList truncated activity entries to one line in the 300 px rail. | A custom `renderItem` with two-line wrapping, keeping the component's animation. | screenshot |
| 21 | Form edge case | An end time earlier than the start (e.g. 23:00 → 00:30) was rejected as invalid. | The form treats it as crossing midnight. The server still rejects zero or negative durations and anything over 24 h. | review |
| 22 | Firestore on serverless | The Firestore `AsyncClient` opens a gRPC aio channel that is bound to the event loop it was created on. Creating it at import time (outside the serving loop) can fail on a serverless runtime. | The client is created lazily and re-created if the running loop changes. | review |
| 23 | Firestore queries | Case-insensitive email lookup and "newest first" logs would need regex or composite indexes that Firestore doesn't support or that must be created by hand. | Store `email_lower` and filter by equality. Every query is a single-field filter or a single-field `order_by`, covered by automatic indexes; revoked keys are filtered in code. Checked against the real Firestore emulator in `test_firestore_repo.py`. | test |
| 24 | Firestore quota | Each 4-second poll re-read the signed-in user, every calendar member and each visible event's metadata. That is about 10,000 document reads an hour for one open tab, so Firestore's free 50,000/day quota would run out in about 5 hours of review. Found by reading the request path after deploying. | A 20-second per-instance read cache in `FirestoreRepository` for users and event metadata (misses are cached too, for events made directly in Google Calendar). Writes through the instance update the cache immediately. Test: `test_read_cache_saves_reads_and_writes_refresh_it`. | review |

## 3. Automated test results

Run with `cd backend && pytest -q --cov=app`:

```
77 passed in 11.6s   (Firestore emulator running)

app/conflicts.py          98%   <- conflict detection + slot suggestion engine
app/services.py           88%
app/mcp_server.py         91%
app/google_calendar.py    82%
app/routers/auth.py       92%
app/security.py          100%
app/firestore_repo.py     89%
TOTAL                     88%
```

| Suite | Tests | What it proves |
|---|---|---|
| `test_conflicts.py` | 32 | The spec example (B 14:00–15:00 vs A 14:30–15:30 → conflict naming A). Back-to-back is allowed on both sides. 5 overlap variants. IST vs UTC conflict and IST vs UTC back-to-back. Self-exclusion on edit. All-day/free events don't block. ≥2 same-day suggestions, exactly 13:30–14:30 and 15:30–16:30. Suggestions inside working hours, not overlapping busy time or each other, never in the past. Full-day fallback to later days. DST day in America/New_York. Custom working hours. Free-slot listing. |
| `test_api.py` | 18 | CRUD round trip with attribution. Cross-user 409 with owner and alternatives, then booking the alternative succeeds. Conflict persisted to the logs. Cross-timezone conflicts. Move keeps duration. Edit by another user keeps ownership. Delete then 404. Live `/events/check`. `/slots`. Validation errors. API-key lifecycle and `claude_mcp` source attribution. Concurrent race → exactly one winner. CORS. Production config guard. |
| `test_mcp.py` | 6 | JSON-RPC over Streamable HTTP as Claude calls it: auth required (session JWTs rejected), tool list, context, **voice flow add → find → move → delete**, **cross-user conflict → alternatives → book option 2 next turn**, update conflicts and error shapes. |
| `test_google_provider.py` | 10 | Mocked Google API: token caching, 401 → refresh and retry, `invalid_grant` → re-auth, missing refresh token, rotated refresh token re-encrypted, pagination and cancelled events dropped, URL-encoding of the calendar ID, 404/403 mapping, `sendUpdates=none`, offline-access consent URL. |
| `test_firestore_repo.py` | 5 | Against the **Firestore emulator**: user upsert keeps id, colour and refresh token across logins; case-insensitive email; API key create, find, touch, revoke (only by its owner); event metadata keeps the original creator; logs come back newest first; polls inside the cache window make zero Firestore reads, and writes refresh the cache. |
| `test_oauth_flow.py` | 6 | Sign-in success (token only in the URL fragment, refresh token encrypted), forged `state` rejected, missing nonce cookie rejected, calendar scope must be granted, consent denied, dev login disabled by default. |

Other end-to-end checks run during development:

- **Full API on Firestore**: the FastAPI app ran against the Firestore emulator; sign-in, create (201), cross-user conflict (409 naming the owner, 3 suggestions), API key auth, activity and conflict logs all worked.
- **Deployment**: backend on Vercel at `https://syncslot-api.vercel.app` (`/health` 200 in about 1 s; `/mcp` returns 401 without a key) and frontend at `https://syncslot-orcin.vercel.app` (0 console errors; sign-in links point at the production API; dev login is hidden).

- **stdio MCP bridge**: a real `mcp` client launched `mcp-server/server.py`, listed the 8 tools, and got a structured conflict (owner, IST label, 3 alternatives) from the live backend.
- **Frontend**: `eslint src` is clean, `next build` succeeds, and a Playwright run (headless Edge) of the landing page, week view, live conflict modal, Connect page and 390 px mobile day view showed **0 console errors**.
- **Live Google Calendar run (two real accounts, production on Vercel + Firestore)**: both accounts signed in with Google and got their own colours; their Google refresh tokens are stored encrypted in Firestore. User A booked a 3:00–4:00 PM IST event through the REST API. User B then asked for 3:30 PM **through the live `/mcp` endpoint**, exactly as Claude calls it. The reply was `status: "conflict"`, naming User A's booking and offering 3 same-day alternatives (2–3 PM, 4–5 PM, 5–6 PM). B booked option 2 through MCP, A's next poll showed both events with their owners, and both were then deleted (one through REST, one through MCP). The events appeared in calendar.google.com.
- **Latency finding**: the first deploy ran in Vercel's default `iad1` (US East) region while Firestore is in `asia-south1`, so `GET /events` took about 1.8 s on the server (several cross-continent Firestore round trips). Pinning the function to `bom1` (Mumbai) in [backend/vercel.json](../backend/vercel.json) brought it to 77–570 ms once warm, well inside the 4-second polling interval.

## 4. What I would do next

- Google Calendar **push notifications** (`events.watch`) plus incremental `syncToken` sync, to replace polling once a verified webhook domain exists.
- A distributed lock (a Firestore-transaction lease) so concurrent Vercel instances serialise writes, not only verify them afterwards.
- OAuth 2.1 for the remote MCP endpoint (claude.ai connector OAuth) in place of the key in the query string.
