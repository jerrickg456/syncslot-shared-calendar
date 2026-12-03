"""Integration tests: REST API + service layer against the in-memory Google Calendar / DB fakes."""

import asyncio

from fastapi.testclient import TestClient

DAY = "2030-03-14"


def book(client, headers, title, start, end, tz="Asia/Kolkata", **extra):
    return client.post("/events", json={"title": title, "start": f"{DAY}T{start}", "end": f"{DAY}T{end}",
                                        "timezone": tz, **extra}, headers=headers)


def test_requires_auth(client):
    assert client.get("/events").status_code == 401
    assert client.post("/events", json={}).status_code == 401
    r = client.get("/events", headers={"Authorization": "Bearer nonsense"})
    assert r.status_code == 401 and r.json()["detail"]["code"] == "unauthorized"


def test_create_and_list_with_attribution(client, user_a, user_b):
    r = book(client, user_a, "Architecture review", "14:30", "15:30", description="Q1 plan")
    assert r.status_code == 201, r.text
    ev = r.json()
    assert ev["owner"]["name"] == "Alice (User A)"
    assert ev["start"] == "2030-03-14T09:00:00Z"  # 14:30 IST
    assert ev["timezone"] == "Asia/Kolkata"
    assert ev["source"] == "web"

    listed = client.get("/events", params={"start": f"{DAY}T00:00", "end": "2030-03-15T00:00",
                                           "tz": "Asia/Kolkata"}, headers=user_b).json()["events"]
    assert [e["title"] for e in listed] == ["Architecture review"]
    assert listed[0]["is_mine"] is False and listed[0]["owner"]["email"] == "alice@example.com"


def test_cross_user_conflict_is_rejected_with_owner_and_alternatives(client, user_a, user_b):
    book(client, user_a, "Architecture review", "14:30", "15:30")
    r = book(client, user_b, "Design sync", "14:00", "15:00")
    assert r.status_code == 409
    body = r.json()
    assert body["conflict"] is True
    assert "Alice (User A)" in body["message"]
    c = body["conflicts"][0]
    assert c["owner"]["email"] == "alice@example.com" and c["is_yours"] is False
    assert "2:30 PM" in c["label"] and "3:30 PM" in c["label"] and "IST" in c["label"]
    assert len(body["suggestions"]) >= 2

    # Resolution: book the first suggested alternative -> succeeds.
    alt = body["suggestions"][0]
    r2 = client.post("/events", json={"title": "Design sync", "start": alt["start"], "end": alt["end"],
                                      "timezone": "Asia/Kolkata"}, headers=user_b)
    assert r2.status_code == 201 and r2.json()["owner"]["email"] == "bob@example.com"

    # Conflict was persisted to the audit log.
    logs = client.get("/conflicts", headers=user_a).json()
    assert logs and logs[0]["actor"]["email"] == "bob@example.com"
    actions = [a["action"] for a in client.get("/activity", headers=user_a).json()]
    assert "conflict_blocked" in actions and actions.count("created") == 2


def test_back_to_back_bookings_are_allowed(client, user_a, user_b):
    assert book(client, user_a, "A", "14:00", "15:00").status_code == 201
    assert book(client, user_b, "B", "15:00", "16:00").status_code == 201
    assert book(client, user_b, "C", "13:00", "14:00").status_code == 201


def test_conflict_detected_across_time_zones(client, user_a, user_b):
    assert book(client, user_a, "IST meeting", "14:00", "15:00", tz="IST").status_code == 201
    r = book(client, user_b, "UTC meeting", "09:00", "10:00", tz="UTC")  # 14:30-15:30 IST
    assert r.status_code == 409
    assert book(client, user_b, "UTC ok", "09:30", "10:30", tz="UTC").status_code == 201  # starts 15:00 IST


def test_duration_minutes_instead_of_end(client, user_a):
    r = client.post("/events", json={"title": "Standup", "start": f"{DAY}T10:00", "duration_minutes": 15,
                                     "timezone": "IST"}, headers=user_a)
    assert r.status_code == 201
    assert r.json()["end"] == "2030-03-14T04:45:00Z"


def test_update_moves_event_keeping_duration_and_checks_conflicts(client, user_a, user_b):
    a = book(client, user_a, "Arch review", "10:00", "11:00").json()
    book(client, user_b, "Bob 1:1", "16:00", "16:30")

    moved = client.patch(f"/events/{a['id']}", json={"start": f"{DAY}T16:30"}, headers=user_a)
    assert moved.status_code == 200
    assert moved.json()["start"] == "2030-03-14T11:00:00Z" and moved.json()["end"] == "2030-03-14T12:00:00Z"

    clash = client.patch(f"/events/{a['id']}", json={"start": f"{DAY}T15:30"}, headers=user_a)
    assert clash.status_code == 409 and "Bob (User B)" in clash.json()["message"]

    # Shrinking within its own slot never conflicts with itself.
    ok = client.patch(f"/events/{a['id']}", json={"end": f"{DAY}T17:00", "title": "Arch review v2"},
                      headers=user_a)
    assert ok.status_code == 200 and ok.json()["title"] == "Arch review v2"
    assert ok.json()["owner"]["email"] == "alice@example.com"


def test_other_user_can_edit_but_ownership_is_kept(client, user_a, user_b):
    a = book(client, user_a, "Shared", "10:00", "11:00").json()
    r = client.patch(f"/events/{a['id']}", json={"title": "Shared (edited by Bob)"}, headers=user_b)
    assert r.status_code == 200
    assert r.json()["owner"]["email"] == "alice@example.com"
    assert r.json()["updated_by"]["email"] == "bob@example.com"


def test_delete_event(client, user_a):
    a = book(client, user_a, "Temp", "10:00", "11:00").json()
    assert client.delete(f"/events/{a['id']}", headers=user_a).status_code == 204
    assert client.get(f"/events/{a['id']}", headers=user_a).status_code == 404
    assert client.delete(f"/events/{a['id']}", headers=user_a).status_code == 404


def test_check_endpoint_for_live_ui_warnings(client, user_a, user_b):
    a = book(client, user_a, "Busy", "14:30", "15:30").json()
    r = client.post("/events/check", json={"start": f"{DAY}T14:00", "end": f"{DAY}T15:00", "timezone": "IST"},
                    headers=user_b).json()
    assert r["conflict"] is True and r["conflicts"][0]["title"] == "Busy"
    free = client.post("/events/check", json={"start": f"{DAY}T15:30", "end": f"{DAY}T16:00",
                                              "timezone": "IST"}, headers=user_b).json()
    assert free["conflict"] is False
    own = client.post("/events/check", json={"start": f"{DAY}T14:30", "end": f"{DAY}T15:30", "timezone": "IST",
                                             "exclude_event_id": a["id"]}, headers=user_a).json()
    assert own["conflict"] is False


def test_free_slots_endpoint(client, user_a):
    book(client, user_a, "Morning", "09:00", "12:00")
    r = client.get("/slots", params={"date": DAY, "duration_minutes": 60, "tz": "IST"}, headers=user_a).json()
    assert r["slots"][0]["start"] == "2030-03-14T06:30:00Z"  # 12:00 IST
    assert len(r["busy"]) == 1


def test_validation_errors(client, user_a):
    r = book(client, user_a, "Bad", "11:00", "10:00")
    assert r.status_code == 422 and "after" in r.json()["detail"]["message"]
    r = book(client, user_a, "Bad tz", "10:00", "11:00", tz="Mars/Olympus")
    assert r.status_code == 422 and "time zone" in r.json()["detail"]["message"]
    r = client.post("/events", json={"title": "", "start": f"{DAY}T10:00"}, headers=user_a)
    assert r.status_code == 422


def test_profile_timezone_preference(client, user_a):
    r = client.patch("/me", json={"timezone": "IST"}, headers=user_a)
    assert r.json()["timezone"] == "Asia/Kolkata"
    assert client.patch("/me", json={"timezone": "Nowhere/City"}, headers=user_a).status_code == 422


def test_api_key_lifecycle_and_source_attribution(client, user_a):
    created = client.post("/api-keys", json={"name": "Claude Desktop"}, headers=user_a).json()
    key = created["key"]
    assert key.startswith("ssk_") and "key_hash" not in created
    k_headers = {"Authorization": f"Bearer {key}"}
    ev = book(client, k_headers, "Via MCP", "10:00", "11:00").json()
    assert ev["source"] == "claude_mcp" and ev["owner"]["email"] == "alice@example.com"

    keys = client.get("/api-keys", headers=user_a).json()
    assert len(keys) == 1 and "key" not in keys[0] and keys[0]["prefix"] == key[:10]
    assert client.delete(f"/api-keys/{created['id']}", headers=user_a).status_code == 204
    assert client.get("/events", headers=k_headers).status_code == 401


def test_concurrent_overlapping_creates_only_one_wins(client, user_a, user_b):
    """Two users race for the same slot: the write lock guarantees exactly one booking."""
    app = client.app
    svc = app.state.container.service
    repo = app.state.container.repo

    async def race():
        ua = await repo.get_user_by_email("alice@example.com")
        ub = await repo.get_user_by_email("bob@example.com")
        return await asyncio.gather(
            svc.create(ua, title="A", start=f"{DAY}T10:00", end=f"{DAY}T11:00", timezone="IST"),
            svc.create(ub, title="B", start=f"{DAY}T10:30", end=f"{DAY}T11:30", timezone="IST"),
            return_exceptions=True,
        )

    results = client.portal.call(race) if hasattr(client, "portal") and client.portal else asyncio.run(race())
    ok = [r for r in results if isinstance(r, dict)]
    errs = [r for r in results if isinstance(r, Exception)]
    assert len(ok) == 1 and len(errs) == 1 and type(errs[0]).__name__ == "ConflictError"


def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["database"] == "up"


def test_cors_preflight(client):
    r = client.options("/events", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST",
                                           "Access-Control-Request-Headers": "authorization,content-type"})
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_production_config_is_validated(settings):
    from app.main import create_app

    settings.environment = "production"
    settings.token_encryption_key = "x"
    settings.mongodb_uri = None
    try:
        create_app(settings)
    except RuntimeError as exc:
        assert "FIREBASE_SERVICE_ACCOUNT_JSON" in str(exc) and "ALLOW_DEV_LOGIN" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("production config validation should fail")
