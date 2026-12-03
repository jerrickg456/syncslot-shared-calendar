"""FirestoreRepository against the Firestore emulator.

Run with the emulator up:  firebase emulators:start --only firestore --project demo-syncslot
and FIRESTORE_EMULATOR_HOST=127.0.0.1:8080. Skipped when the emulator isn't configured.
"""

import os
import uuid

import pytest

pytestmark = pytest.mark.skipif(not os.getenv("FIRESTORE_EMULATOR_HOST"), reason="Firestore emulator not running")


@pytest.fixture
async def repo():
    from google.auth.credentials import AnonymousCredentials

    from app.firestore_repo import FirestoreRepository

    r = FirestoreRepository(project_id="demo-syncslot", service_account_json=None,
                            prefix=f"t{uuid.uuid4().hex[:8]}_")
    # The emulator accepts anonymous credentials; avoid looking up ADC on the test machine.
    from google.cloud import firestore

    client = firestore.AsyncClient(project="demo-syncslot", credentials=AnonymousCredentials())
    import asyncio

    r._client, r._loop = client, asyncio.get_running_loop()
    await r.init()
    yield r
    await r.close()


async def test_users_upsert_and_lookup(repo):
    assert await repo.ping()
    a = await repo.upsert_google_user(google_sub="sub-a", email="Alice@Example.com", name="Alice",
                                      picture=None, refresh_token_enc="enc1")
    b = await repo.upsert_google_user(google_sub="sub-b", email="bob@example.com", name="Bob",
                                      picture=None, refresh_token_enc=None)
    assert a["color"] != b["color"]
    # second login keeps the id and colour, refreshes the token
    a2 = await repo.upsert_google_user(google_sub="sub-a", email="alice@example.com", name="Alice A",
                                       picture="p", refresh_token_enc="enc2")
    assert a2["_id"] == a["_id"] and a2["color"] == a["color"] and a2["refresh_token_enc"] == "enc2"
    # login without a new refresh token keeps the old one
    a3 = await repo.upsert_google_user(google_sub="sub-a", email="alice@example.com", name="Alice A",
                                       picture="p", refresh_token_enc=None)
    assert a3["refresh_token_enc"] == "enc2"
    assert (await repo.get_user_by_email("ALICE@example.com"))["_id"] == a["_id"]
    assert [u["name"] for u in await repo.list_users()] == ["Alice A", "Bob"]
    updated = await repo.update_user(b["_id"], {"timezone": "Europe/London"})
    assert updated["timezone"] == "Europe/London"
    assert await repo.update_user("missing", {"timezone": "UTC"}) is None


async def test_api_keys_lifecycle(repo):
    k = await repo.create_api_key({"user_id": "u1", "key_hash": "h1", "prefix": "ssk_ab", "name": "Claude"})
    assert (await repo.find_api_key("h1"))["_id"] == k["_id"]
    await repo.touch_api_key(k["_id"])
    keys = await repo.list_api_keys("u1")
    assert len(keys) == 1 and keys[0]["last_used_at"] is not None
    assert not await repo.revoke_api_key("someone-else", k["_id"])
    assert await repo.revoke_api_key("u1", k["_id"])
    assert await repo.find_api_key("h1") is None
    assert await repo.list_api_keys("u1") == []


async def test_event_meta_keeps_original_creator(repo):
    await repo.upsert_event_meta("ev1", {"title": "Sync"}, on_insert={"created_by": "a", "title": "x"})
    await repo.upsert_event_meta("ev1", {"title": "Sync 2", "updated_by": "b"}, on_insert={"created_by": "b"})
    meta = await repo.get_event_meta(["ev1", "nope"])
    assert list(meta) == ["ev1"]
    assert meta["ev1"]["created_by"] == "a" and meta["ev1"]["title"] == "Sync 2"
    assert await repo.get_event_meta([]) == {}


async def test_logs_are_newest_first(repo):
    import asyncio

    for i in range(3):
        await repo.log_activity({"action": "created", "n": i})
        await asyncio.sleep(0.02)  # distinct timestamps; Windows clock ticks are coarse
    await repo.log_conflict({"requested_by": "a", "conflicts": [{"event_id": "e1"}]})
    acts = await repo.list_activity(limit=2)
    assert [a["n"] for a in acts] == [2, 1]
    assert (await repo.list_conflicts())[0]["conflicts"][0]["event_id"] == "e1"


async def test_read_cache_saves_reads_and_writes_refresh_it(repo):
    a = await repo.upsert_google_user(google_sub="sub-c", email="c@example.com", name="Cara",
                                      picture=None, refresh_token_enc=None)
    await repo.upsert_event_meta("ev9", {"title": "Sync"}, on_insert={"created_by": a["_id"]})
    assert [u["name"] for u in await repo.list_users()] == ["Cara"]
    assert (await repo.get_user(a["_id"]))["name"] == "Cara"
    assert (await repo.get_event_meta(["ev9", "unknown"]))["ev9"]["title"] == "Sync"

    # Polls inside the cache window don't touch Firestore at all.
    real_query, real_col = repo._query, repo._col

    def boom(*_a, **_k):
        raise AssertionError("cached read hit Firestore")

    repo._query, repo._col = boom, boom
    try:
        assert [u["name"] for u in await repo.list_users()] == ["Cara"]
        assert (await repo.get_user(a["_id"]))["name"] == "Cara"
        meta = await repo.get_event_meta(["ev9", "unknown"])
        assert list(meta) == ["ev9"]
        meta["ev9"]["title"] = "mutated by caller"  # callers get copies
        assert (await repo.get_event_meta(["ev9"]))["ev9"]["title"] == "Sync"
    finally:
        repo._query, repo._col = real_query, real_col

    # Writes through this instance are visible immediately.
    await repo.update_user(a["_id"], {"timezone": "UTC"})
    assert (await repo.get_user(a["_id"]))["timezone"] == "UTC"
    assert (await repo.list_users())[0]["timezone"] == "UTC"
    await repo.upsert_event_meta("ev9", {"title": "Sync 2"})
    assert (await repo.get_event_meta(["ev9"]))["ev9"]["title"] == "Sync 2"
