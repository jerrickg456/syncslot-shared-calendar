"""Vercel entrypoint: Vercel's Python runtime auto-detects a FastAPI `app` in index.py."""

from app.main import app  # noqa: F401
