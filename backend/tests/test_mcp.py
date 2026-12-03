"""End-to-end tests of the remote MCP endpoint (JSON-RPC over Streamable HTTP), as Claude would call it."""

import json

import pytest

DAY = "2030-03-14"
HDRS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
        "Mcp-Protocol-Version": "2025-06-18"}


@pytest.fixture
def key_a(client, user_a):
    return client.post("/api-keys", json={"name": "claude"}, headers=user_a).json()["key"]


@pytest.fixture
def key_b(client, user_b):
    return client.post("/api-keys", json={"name": "claude"}, headers=user_b).json()["key"]


def call(client, key, tool, args=None, via_query=False):
    url = f"/mcp?key={key}" if via_query else "/mcp"
    headers = dict(HDRS) if via_query else {**HDRS, "Authorization": f"Bearer {key}"}
    r = client.post(url, headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                                "params": {"name": tool, "arguments": args or {}}})
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert not result.get("isError"), result
    return result.get("structuredContent") or json.loads(result["content"][0]["text"])


def test_mcp_rejects_missing_or_session_tokens(client, user_a):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    assert client.post("/mcp", json=body, headers=HDRS).status_code == 401
    # A web session JWT is not accepted on /mcp - only user-scoped API keys.
    assert client.post("/mcp", json=body, headers={**HDRS, **user_a}).status_code == 401


def test_mcp_lists_tools(client, key_a):
    r = client.post("/mcp", headers={**HDRS, "Authorization": f"Bearer {key_a}"},
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    names = {t["name"] for t in r.json()["result"]["tools"]}
    assert {"get_scheduling_context", "list_events", "find_events", "check_availability", "find_free_slots",
            "create_event", "update_event", "delete_event"} <= names


def test_mcp_context(client, key_a):
    ctx = call(client, key_a, "get_scheduling_context")
    assert ctx["you"]["email"] == "alice@example.com"
    assert ctx["timezone"] == "Asia/Kolkata" and "tomorrow" in ctx


def test_voice_flow_add_edit_remove(client, key_a, user_a):
    # "Schedule a 1-hour design sync on 14 March at 3 PM IST"
    created = call(client, key_a, "create_event", {"title": "Design sync", "start": f"{DAY}T15:00",
                                                    "duration_minutes": 60, "timezone": "IST"})
    assert created["status"] == "created" and "3:00 PM" in created["event"]["when"]

    # "Move my design sync to 4:30 PM"
    found = call(client, key_a, "find_events", {"query": "design sync", "date_from": DAY, "mine_only": True})
    assert found["count"] == 1
    eid = found["matches"][0]["event_id"]
    moved = call(client, key_a, "update_event", {"event_id": eid, "start": f"{DAY}T16:30"})
    assert moved["status"] == "updated" and "4:30 PM" in moved["event"]["when"] and "5:30 PM" in moved["event"]["when"]

    web = client.get(f"/events/{eid}", headers=user_a).json()
    assert web["source"] == "claude_mcp" and web["start"] == "2030-03-14T11:00:00Z"

    # "Cancel the design sync"
    deleted = call(client, key_a, "delete_event", {"event_id": eid}, via_query=True)
    assert deleted["status"] == "deleted"
    assert client.get(f"/events/{eid}", headers=user_a).status_code == 404


def test_conversational_conflict_resolution_across_users(client, key_a, key_b):
    call(client, key_a, "create_event", {"title": "Architecture review", "start": f"{DAY}T14:30",
                                         "end": f"{DAY}T15:30", "timezone": "IST"})
    clash = call(client, key_b, "create_event", {"title": "Design sync", "start": f"{DAY}T14:00",
                                                 "end": f"{DAY}T15:00", "timezone": "IST"})
    assert clash["status"] == "conflict"
    assert clash["conflicting_bookings"][0]["booked_by"] == "Alice (User A)"
    assert "2:30 PM" in clash["conflicting_bookings"][0]["when"]
    assert len(clash["suggested_alternatives"]) >= 2

    # Next turn: user picks option 2
    choice = clash["suggested_alternatives"][1]
    booked = call(client, key_b, "create_event", {"title": "Design sync", "start": choice["start"],
                                                  "end": choice["end"], "timezone": "IST"})
    assert booked["status"] == "created"
    listed = call(client, key_a, "list_events", {"date_from": DAY})
    assert {e["booked_by"] for e in listed["events"]} == {"Alice (User A)", "Bob (User B)"}


def test_mcp_update_conflict_and_errors(client, key_a, key_b):
    a = call(client, key_a, "create_event", {"title": "A", "start": f"{DAY}T10:00", "timezone": "IST"})
    b = call(client, key_b, "create_event", {"title": "B", "start": f"{DAY}T12:00", "timezone": "IST"})
    clash = call(client, key_b, "update_event", {"event_id": b["event"]["event_id"], "start": f"{DAY}T10:30"})
    assert clash["status"] == "conflict" and clash["action_attempted"] == "update"
    assert call(client, key_a, "delete_event", {"event_id": "nope"})["status"] == "error"
    bad = call(client, key_a, "create_event", {"title": "x", "start": "not a date"})
    assert bad["status"] == "error"
    assert call(client, key_a, "check_availability", {"start": f"{DAY}T11:00", "end": f"{DAY}T12:00",
                                                       "timezone": "IST"})["status"] == "free"
    slots = call(client, key_a, "find_free_slots", {"date": DAY, "duration_minutes": 60, "timezone": "IST"})
    assert slots["status"] == "ok" and slots["slots"]
    assert a["status"] == "created"
