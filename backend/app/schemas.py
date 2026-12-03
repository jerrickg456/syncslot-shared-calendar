"""Request bodies for the REST API."""

from __future__ import annotations

from pydantic import BaseModel, Field


class EventCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    start: str = Field(description="ISO-8601. Naive values are wall-clock time in `timezone`.",
                       examples=["2026-12-04T15:00"])
    end: str | None = Field(default=None, examples=["2026-12-04T16:00"])
    duration_minutes: int | None = Field(default=None, ge=5, le=1440)
    timezone: str | None = Field(default=None, examples=["Asia/Kolkata", "IST", "UTC"])
    description: str | None = Field(default=None, max_length=8000)


class EventUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    start: str | None = None
    end: str | None = None
    duration_minutes: int | None = Field(default=None, ge=5, le=1440)
    timezone: str | None = None
    description: str | None = Field(default=None, max_length=8000)


class ConflictCheck(BaseModel):
    start: str
    end: str | None = None
    duration_minutes: int | None = Field(default=None, ge=5, le=1440)
    timezone: str | None = None
    exclude_event_id: str | None = None
    title: str | None = Field(default=None, max_length=200)


class ProfileUpdate(BaseModel):
    timezone: str | None = None
    name: str | None = Field(default=None, min_length=1, max_length=80)


class ApiKeyCreate(BaseModel):
    name: str = Field(default="Claude MCP", min_length=1, max_length=60)


class DevLogin(BaseModel):
    email: str
    name: str
