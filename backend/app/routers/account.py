"""User-scoped API keys (used by the Claude MCP server) and the activity / conflict audit trail."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from ..deps import Container, current_user, get_container
from ..schemas import ApiKeyCreate
from ..security import generate_api_key
from ..serialize import clean

router = APIRouter(tags=["account"])

MAX_KEYS = 10


@router.get("/api-keys", summary="List your active API keys (secrets are never returned)")
async def list_keys(user: dict = Depends(current_user), c: Container = Depends(get_container)):
    return [clean(k) for k in await c.repo.list_api_keys(user["_id"])]


@router.post("/api-keys", status_code=201, summary="Create a user-scoped API key for the MCP server")
async def create_key(body: ApiKeyCreate, user: dict = Depends(current_user), c: Container = Depends(get_container)):
    if len(await c.repo.list_api_keys(user["_id"])) >= MAX_KEYS:
        raise HTTPException(400, detail={"code": "too_many_keys", "message": f"Revoke a key first (max {MAX_KEYS})."})
    raw, digest, prefix = generate_api_key()
    doc = await c.repo.create_api_key({"user_id": user["_id"], "name": body.name, "key_hash": digest,
                                       "prefix": prefix})
    return {**clean(doc), "key": raw, "warning": "Copy this key now - it will not be shown again."}


@router.delete("/api-keys/{key_id}", status_code=204, summary="Revoke an API key")
async def revoke_key(key_id: str, user: dict = Depends(current_user), c: Container = Depends(get_container)):
    if not await c.repo.revoke_api_key(user["_id"], key_id):
        raise HTTPException(404, detail={"code": "not_found", "message": "API key not found."})


@router.get("/activity", summary="Recent create / edit / delete / conflict activity")
async def activity(limit: int = Query(40, ge=1, le=200), _: dict = Depends(current_user),
                   c: Container = Depends(get_container)):
    return [clean(a) for a in await c.repo.list_activity(limit)]


@router.get("/conflicts", summary="Conflict log (blocked bookings with suggested alternatives)")
async def conflicts(limit: int = Query(40, ge=1, le=200), _: dict = Depends(current_user),
                    c: Container = Depends(get_container)):
    return [clean(a) for a in await c.repo.list_conflicts(limit)]
