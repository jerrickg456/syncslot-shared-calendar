"""Firebase Cloud Firestore implementation of the `Repository` protocol.

Collections: users, api_keys, event_meta (doc id = Google event id), conflict_logs, activity.
Every query here is a single-field equality or a single-field order_by, so Firestore's automatic
indexes cover them and no composite index has to be created by hand.

Credentials come from the environment only: FIREBASE_SERVICE_ACCOUNT_JSON (the key file's JSON,
raw or base64) or Application Default Credentials. Nothing is read from the repository.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import json
import logging
import time
from typing import Any

from .db import _pick_color, new_id
from .timeutil import now_utc

log = logging.getLogger("calendar.firestore")


def _load_service_account(raw: str | None) -> dict | None:
    if not raw:
        return None
    raw = raw.strip()
    if not raw.startswith("{"):
        raw = base64.b64decode(raw).decode("utf-8")
    return json.loads(raw)


class FirestoreRepository:
    def __init__(self, *, project_id: str | None, service_account_json: str | None,
                 database: str = "(default)", prefix: str = "", cache_seconds: float = 20.0) -> None:
        self._info = _load_service_account(service_account_json)
        self._project = project_id or (self._info or {}).get("project_id")
        self._database = database
        self._prefix = prefix
        self._client: Any = None
        self._loop: asyncio.AbstractEventLoop | None = None
        # Short per-instance read cache. The web app polls every 4 s and each poll needs the user,
        # every calendar member and the metadata of each visible event; without this, one open tab
        # costs ~10k document reads an hour against Firestore's 50k/day free quota. Writes made
        # through this instance update or clear the cache immediately; other instances catch up
        # within `cache_seconds`.
        self._ttl = cache_seconds
        self._users: tuple[float, list[dict]] | None = None
        self._user: dict[str, tuple[float, dict]] = {}
        self._meta: dict[str, tuple[float, dict | None]] = {}

    def _fresh(self, stamp: float) -> bool:
        return time.monotonic() - stamp < self._ttl

    def _forget_users(self) -> None:
        self._users = None
        self._user.clear()

    # The gRPC aio channel is bound to the event loop it was created on; serverless runtimes may
    # hand us a fresh loop, so (re)create the client lazily per loop.
    @property
    def client(self):
        loop = asyncio.get_running_loop()
        if self._client is None or self._loop is not loop:
            from google.cloud import firestore

            creds = None
            if self._info:
                from google.oauth2 import service_account

                creds = service_account.Credentials.from_service_account_info(self._info)
            self._client = firestore.AsyncClient(project=self._project, credentials=creds, database=self._database)
            self._loop = loop
        return self._client

    def _col(self, name: str):
        return self.client.collection(self._prefix + name)

    @staticmethod
    def _doc(snap) -> dict | None:
        if not snap.exists:
            return None
        d = snap.to_dict() or {}
        d["_id"] = snap.id
        return d

    @staticmethod
    def _eq(field: str, value: Any):
        from google.cloud.firestore_v1.base_query import FieldFilter

        return FieldFilter(field, "==", value)

    async def _query(self, q) -> list[dict]:
        return [self._doc(s) async for s in q.stream()]

    # ------------------------------------------------------------------ lifecycle

    async def init(self) -> None:
        return None

    async def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except Exception:  # noqa: BLE001
                pass
            self._client = None

    async def ping(self) -> bool:
        try:
            await self._col("users").limit(1).get()
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("firestore ping failed: %s", exc)
            return False

    # ------------------------------------------------------------------ users

    async def _find_user(self, field: str, value: str) -> dict | None:
        docs = await self._query(self._col("users").where(filter=self._eq(field, value)).limit(1))
        return docs[0] if docs else None

    async def upsert_google_user(self, *, google_sub, email, name, picture, refresh_token_enc):
        now = now_utc()
        fields: dict[str, Any] = {"google_sub": google_sub, "email": email, "email_lower": email.lower(),
                                  "name": name, "picture": picture, "updated_at": now, "last_login_at": now}
        if refresh_token_enc:
            fields["refresh_token_enc"] = refresh_token_enc
        existing = await self._find_user("google_sub", google_sub) or await self._find_user("email_lower", email.lower())
        if existing:
            ref = self._col("users").document(existing["_id"])
            await ref.set(fields, merge=True)
            self._forget_users()
            return self._doc(await ref.get())
        self._forget_users()
        count = len([s async for s in self._col("users").select([]).stream()])
        doc = {**fields, "color": _pick_color(count), "timezone": None, "created_at": now}
        doc.setdefault("refresh_token_enc", None)
        uid = new_id()
        await self._col("users").document(uid).set(doc)
        return {"_id": uid, **doc}

    async def get_user(self, user_id):
        hit = self._user.get(user_id)
        if hit and self._fresh(hit[0]):
            return copy.deepcopy(hit[1])
        doc = self._doc(await self._col("users").document(user_id).get())
        if doc:
            self._user[user_id] = (time.monotonic(), copy.deepcopy(doc))
        return doc

    async def get_user_by_email(self, email):
        return await self._find_user("email_lower", email.lower())

    async def list_users(self):
        if self._users and self._fresh(self._users[0]):
            return copy.deepcopy(self._users[1])
        users = sorted(await self._query(self._col("users")), key=lambda u: u["created_at"])
        self._users = (time.monotonic(), copy.deepcopy(users))
        return users

    async def update_user(self, user_id, fields):
        ref = self._col("users").document(user_id)
        if not (await ref.get()).exists:
            return None
        await ref.set({**fields, "updated_at": now_utc()}, merge=True)
        self._forget_users()
        return self._doc(await ref.get())

    # ------------------------------------------------------------------ api keys

    async def create_api_key(self, doc):
        doc = {"created_at": now_utc(), "last_used_at": None, "revoked": False, **doc}
        kid = new_id()
        await self._col("api_keys").document(kid).set(doc)
        return {"_id": kid, **doc}

    async def find_api_key(self, key_hash):
        docs = await self._query(self._col("api_keys").where(filter=self._eq("key_hash", key_hash)).limit(2))
        live = [d for d in docs if not d.get("revoked")]
        return live[0] if live else None

    async def list_api_keys(self, user_id):
        docs = await self._query(self._col("api_keys").where(filter=self._eq("user_id", user_id)))
        live = [d for d in docs if not d.get("revoked")]
        return sorted(live, key=lambda k: k["created_at"], reverse=True)

    async def revoke_api_key(self, user_id, key_id):
        ref = self._col("api_keys").document(key_id)
        doc = self._doc(await ref.get())
        if not doc or doc.get("user_id") != user_id or doc.get("revoked"):
            return False
        await ref.set({"revoked": True, "revoked_at": now_utc()}, merge=True)
        return True

    async def touch_api_key(self, key_id):
        await self._col("api_keys").document(key_id).set({"last_used_at": now_utc()}, merge=True)

    # ------------------------------------------------------------------ event metadata

    async def upsert_event_meta(self, event_id, fields, on_insert=None):
        ref = self._col("event_meta").document(event_id)
        snap = await ref.get()
        data = dict(fields)
        if not snap.exists and on_insert:
            data = {**{k: v for k, v in on_insert.items() if k not in fields}, **data}
        await ref.set(data, merge=True)
        doc = self._doc(await ref.get())
        self._meta[event_id] = (time.monotonic(), copy.deepcopy(doc))
        return doc

    async def get_event_meta(self, event_ids):
        if not event_ids:
            return {}
        out: dict[str, dict] = {}
        missing = []
        for i in event_ids:
            hit = self._meta.get(i)
            if hit and self._fresh(hit[0]):
                if hit[1] is not None:
                    out[i] = copy.deepcopy(hit[1])
            else:
                missing.append(i)
        if missing:
            refs = [self._col("event_meta").document(i) for i in missing]
            now = time.monotonic()
            async for snap in self.client.get_all(refs):
                d = self._doc(snap)
                self._meta[snap.id] = (now, copy.deepcopy(d))  # cache misses too (events made in Google Calendar)
                if d:
                    out[d["_id"]] = d
        return out

    # ------------------------------------------------------------------ logs

    async def _append(self, name: str, doc: dict) -> dict:
        doc = {"at": now_utc(), **doc}
        did = new_id()
        await self._col(name).document(did).set(doc)
        return {"_id": did, **doc}

    async def _recent(self, name: str, limit: int) -> list[dict]:
        from google.cloud import firestore

        return await self._query(self._col(name).order_by("at", direction=firestore.Query.DESCENDING).limit(limit))

    async def log_conflict(self, doc):
        return await self._append("conflict_logs", doc)

    async def list_conflicts(self, limit=50):
        return await self._recent("conflict_logs", limit)

    async def log_activity(self, doc):
        return await self._append("activity", doc)

    async def list_activity(self, limit=50):
        return await self._recent("activity", limit)
