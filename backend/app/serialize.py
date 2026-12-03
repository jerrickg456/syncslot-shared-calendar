"""Convert DB documents into safe JSON (no secrets, ISO timestamps)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .timeutil import iso_utc

_SECRET_FIELDS = {"refresh_token_enc", "key_hash", "google_sub"}


def clean(value: Any) -> Any:
    if isinstance(value, datetime):
        return iso_utc(value)
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if k in _SECRET_FIELDS:
                continue
            out["id" if k == "_id" else k] = clean(v)
        return out
    if isinstance(value, list):
        return [clean(v) for v in value]
    return value


def public_user(user: dict) -> dict:
    return {
        "id": user["_id"],
        "email": user["email"],
        "name": user.get("name") or user["email"],
        "picture": user.get("picture"),
        "color": user.get("color"),
        "timezone": user.get("timezone"),
        "google_connected": bool(user.get("refresh_token_enc")),
    }
