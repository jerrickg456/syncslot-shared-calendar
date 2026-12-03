"""Persistence layer: users, API keys, event metadata, conflict logs and activity.

`FirestoreRepository` (app/firestore_repo.py) targets Firebase Cloud Firestore in production,
`MongoRepository` targets MongoDB Atlas, and `MemoryRepository` has the same interface for unit
tests / local development without a DB.
"""

from __future__ import annotations

import copy
import uuid
from typing import Any, Protocol

from pymongo import ASCENDING, DESCENDING, AsyncMongoClient, ReturnDocument

from .timeutil import now_utc

# Person colours. Red/coral is deliberately absent: it is reserved for conflicts in the UI.
USER_COLORS = ["#7C5CFF", "#0FA89A", "#E8930C", "#2F8FEA", "#C04FD8", "#6BA21B"]


def new_id() -> str:
    return uuid.uuid4().hex


class Repository(Protocol):
    async def init(self) -> None: ...
    async def close(self) -> None: ...
    async def ping(self) -> bool: ...

    # users
    async def upsert_google_user(self, *, google_sub: str, email: str, name: str, picture: str | None,
                                 refresh_token_enc: str | None) -> dict: ...
    async def get_user(self, user_id: str) -> dict | None: ...
    async def get_user_by_email(self, email: str) -> dict | None: ...
    async def list_users(self) -> list[dict]: ...
    async def update_user(self, user_id: str, fields: dict) -> dict | None: ...

    # api keys
    async def create_api_key(self, doc: dict) -> dict: ...
    async def find_api_key(self, key_hash: str) -> dict | None: ...
    async def list_api_keys(self, user_id: str) -> list[dict]: ...
    async def revoke_api_key(self, user_id: str, key_id: str) -> bool: ...
    async def touch_api_key(self, key_id: str) -> None: ...

    # event metadata
    async def upsert_event_meta(self, event_id: str, fields: dict, on_insert: dict | None = None) -> dict: ...
    async def get_event_meta(self, event_ids: list[str]) -> dict[str, dict]: ...

    # logs
    async def log_conflict(self, doc: dict) -> dict: ...
    async def list_conflicts(self, limit: int = 50) -> list[dict]: ...
    async def log_activity(self, doc: dict) -> dict: ...
    async def list_activity(self, limit: int = 50) -> list[dict]: ...


def _pick_color(existing_count: int) -> str:
    return USER_COLORS[existing_count % len(USER_COLORS)]


# --------------------------------------------------------------------------- memory


class MemoryRepository:
    def __init__(self) -> None:
        self.users: dict[str, dict] = {}
        self.api_keys: dict[str, dict] = {}
        self.event_meta: dict[str, dict] = {}
        self.conflicts: list[dict] = []
        self.activity: list[dict] = []

    async def init(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def ping(self) -> bool:
        return True

    async def upsert_google_user(self, *, google_sub, email, name, picture, refresh_token_enc):
        now = now_utc()
        for user in self.users.values():
            if user["google_sub"] == google_sub or user["email"].lower() == email.lower():
                user.update(google_sub=google_sub, email=email, name=name, picture=picture,
                            updated_at=now, last_login_at=now)
                if refresh_token_enc:
                    user["refresh_token_enc"] = refresh_token_enc
                return copy.deepcopy(user)
        user = {
            "_id": new_id(), "google_sub": google_sub, "email": email, "name": name, "picture": picture,
            "color": _pick_color(len(self.users)), "timezone": None, "refresh_token_enc": refresh_token_enc,
            "created_at": now, "updated_at": now, "last_login_at": now,
        }
        self.users[user["_id"]] = user
        return copy.deepcopy(user)

    async def get_user(self, user_id):
        u = self.users.get(user_id)
        return copy.deepcopy(u) if u else None

    async def get_user_by_email(self, email):
        for u in self.users.values():
            if u["email"].lower() == email.lower():
                return copy.deepcopy(u)
        return None

    async def list_users(self):
        return [copy.deepcopy(u) for u in sorted(self.users.values(), key=lambda u: u["created_at"])]

    async def update_user(self, user_id, fields):
        u = self.users.get(user_id)
        if not u:
            return None
        u.update(fields, updated_at=now_utc())
        return copy.deepcopy(u)

    async def create_api_key(self, doc):
        doc = {"_id": new_id(), "created_at": now_utc(), "last_used_at": None, "revoked": False, **doc}
        self.api_keys[doc["_id"]] = doc
        return copy.deepcopy(doc)

    async def find_api_key(self, key_hash):
        for k in self.api_keys.values():
            if k["key_hash"] == key_hash and not k["revoked"]:
                return copy.deepcopy(k)
        return None

    async def list_api_keys(self, user_id):
        keys = [k for k in self.api_keys.values() if k["user_id"] == user_id and not k["revoked"]]
        return [copy.deepcopy(k) for k in sorted(keys, key=lambda k: k["created_at"], reverse=True)]

    async def revoke_api_key(self, user_id, key_id):
        k = self.api_keys.get(key_id)
        if not k or k["user_id"] != user_id or k["revoked"]:
            return False
        k["revoked"] = True
        return True

    async def touch_api_key(self, key_id):
        if key_id in self.api_keys:
            self.api_keys[key_id]["last_used_at"] = now_utc()

    async def upsert_event_meta(self, event_id, fields, on_insert=None):
        doc = self.event_meta.get(event_id)
        if doc is None:
            doc = {"_id": event_id, **(on_insert or {})}
            self.event_meta[event_id] = doc
        doc.update(fields)
        return copy.deepcopy(doc)

    async def get_event_meta(self, event_ids):
        return {i: copy.deepcopy(self.event_meta[i]) for i in event_ids if i in self.event_meta}

    async def log_conflict(self, doc):
        doc = {"_id": new_id(), "at": now_utc(), **doc}
        self.conflicts.append(doc)
        return copy.deepcopy(doc)

    async def list_conflicts(self, limit=50):
        return [copy.deepcopy(d) for d in sorted(self.conflicts, key=lambda d: d["at"], reverse=True)[:limit]]

    async def log_activity(self, doc):
        doc = {"_id": new_id(), "at": now_utc(), **doc}
        self.activity.append(doc)
        return copy.deepcopy(doc)

    async def list_activity(self, limit=50):
        return [copy.deepcopy(d) for d in sorted(self.activity, key=lambda d: d["at"], reverse=True)[:limit]]


# --------------------------------------------------------------------------- mongo


class MongoRepository:
    def __init__(self, uri: str, db_name: str) -> None:
        self.client: AsyncMongoClient = AsyncMongoClient(uri, tz_aware=True, serverSelectionTimeoutMS=8000,
                                                         appname="syncslot-calendar")
        self.db = self.client[db_name]
        self.users = self.db["users"]
        self.api_keys = self.db["api_keys"]
        self.event_meta = self.db["event_meta"]
        self.conflicts = self.db["conflict_logs"]
        self.activity = self.db["activity"]

    async def init(self) -> None:
        await self.users.create_index([("email", ASCENDING)], unique=True)
        await self.users.create_index([("google_sub", ASCENDING)], unique=True, sparse=True)
        await self.api_keys.create_index([("key_hash", ASCENDING)], unique=True)
        await self.api_keys.create_index([("user_id", ASCENDING)])
        await self.conflicts.create_index([("at", DESCENDING)])
        await self.activity.create_index([("at", DESCENDING)])

    async def close(self) -> None:
        await self.client.close()

    async def ping(self) -> bool:
        try:
            await self.db.command("ping")
            return True
        except Exception:  # noqa: BLE001
            return False

    async def upsert_google_user(self, *, google_sub, email, name, picture, refresh_token_enc):
        now = now_utc()
        existing = await self.users.find_one({"$or": [{"google_sub": google_sub}, {"email": email}]})
        fields: dict[str, Any] = {"google_sub": google_sub, "email": email, "name": name, "picture": picture,
                                  "updated_at": now, "last_login_at": now}
        if refresh_token_enc:
            fields["refresh_token_enc"] = refresh_token_enc
        if existing:
            return await self.users.find_one_and_update({"_id": existing["_id"]}, {"$set": fields},
                                                        return_document=ReturnDocument.AFTER)
        count = await self.users.count_documents({})
        doc = {"_id": new_id(), **fields, "color": _pick_color(count), "timezone": None, "created_at": now}
        doc.setdefault("refresh_token_enc", None)
        await self.users.insert_one(doc)
        return doc

    async def get_user(self, user_id):
        return await self.users.find_one({"_id": user_id})

    async def get_user_by_email(self, email):
        return await self.users.find_one({"email": {"$regex": f"^{_re_escape(email)}$", "$options": "i"}})

    async def list_users(self):
        return await self.users.find({}).sort("created_at", ASCENDING).to_list(None)

    async def update_user(self, user_id, fields):
        return await self.users.find_one_and_update({"_id": user_id}, {"$set": {**fields, "updated_at": now_utc()}},
                                                    return_document=ReturnDocument.AFTER)

    async def create_api_key(self, doc):
        doc = {"_id": new_id(), "created_at": now_utc(), "last_used_at": None, "revoked": False, **doc}
        await self.api_keys.insert_one(doc)
        return doc

    async def find_api_key(self, key_hash):
        return await self.api_keys.find_one({"key_hash": key_hash, "revoked": False})

    async def list_api_keys(self, user_id):
        return await self.api_keys.find({"user_id": user_id, "revoked": False}).sort("created_at", DESCENDING).to_list(None)

    async def revoke_api_key(self, user_id, key_id):
        res = await self.api_keys.update_one({"_id": key_id, "user_id": user_id, "revoked": False},
                                             {"$set": {"revoked": True, "revoked_at": now_utc()}})
        return res.modified_count == 1

    async def touch_api_key(self, key_id):
        await self.api_keys.update_one({"_id": key_id}, {"$set": {"last_used_at": now_utc()}})

    async def upsert_event_meta(self, event_id, fields, on_insert=None):
        update: dict[str, Any] = {"$set": fields}
        if on_insert:
            update["$setOnInsert"] = {k: v for k, v in on_insert.items() if k not in fields}
        return await self.event_meta.find_one_and_update({"_id": event_id}, update, upsert=True,
                                                         return_document=ReturnDocument.AFTER)

    async def get_event_meta(self, event_ids):
        if not event_ids:
            return {}
        docs = await self.event_meta.find({"_id": {"$in": event_ids}}).to_list(None)
        return {d["_id"]: d for d in docs}

    async def log_conflict(self, doc):
        doc = {"_id": new_id(), "at": now_utc(), **doc}
        await self.conflicts.insert_one(doc)
        return doc

    async def list_conflicts(self, limit=50):
        return await self.conflicts.find({}).sort("at", DESCENDING).limit(limit).to_list(None)

    async def log_activity(self, doc):
        doc = {"_id": new_id(), "at": now_utc(), **doc}
        await self.activity.insert_one(doc)
        return doc

    async def list_activity(self, limit=50):
        return await self.activity.find({}).sort("at", DESCENDING).limit(limit).to_list(None)


def _re_escape(text: str) -> str:
    import re

    return re.escape(text)


def build_repository(settings) -> Repository:
    backend = settings.database_backend
    if backend == "firestore":
        from .firestore_repo import FirestoreRepository

        return FirestoreRepository(project_id=settings.firebase_project_id,
                                   service_account_json=settings.firebase_service_account_json,
                                   database=settings.firestore_database,
                                   prefix=settings.firestore_collection_prefix)
    if backend == "mongodb":
        return MongoRepository(settings.mongodb_uri, settings.mongodb_db)
    return MemoryRepository()
