"""FastAPI entry point: REST API + remote MCP endpoint (/mcp) in one always-warm service."""

from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from starlette.routing import Route

from .config import Settings, get_settings
from .db import build_repository
from .deps import Container
from .google_calendar import CalendarError, GoogleCalendarProvider, GoogleOAuth, MemoryCalendarProvider, TokenCipher
from .mcp_server import McpAuthMiddleware, build_mcp
from .routers import account, auth, events
from .services import EventService, ValidationError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("calendar")


def build_container(settings: Settings) -> Container:
    repo = build_repository(settings.mongodb_uri, settings.mongodb_db)
    http = httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=5.0),
                             limits=httpx.Limits(max_keepalive_connections=20, max_connections=50), http2=False)
    cipher = TokenCipher(settings.fernet_key)
    if settings.calendar_backend == "memory":
        provider = MemoryCalendarProvider(settings.shared_calendar_id or "shared-demo@group.calendar.google.com",
                                          settings.default_timezone)
    else:
        provider = GoogleCalendarProvider(settings, repo, http, cipher)
    service = EventService(settings, repo, provider)
    return Container(settings=settings, repo=repo, provider=provider, service=service,
                     oauth=GoogleOAuth(settings, http), cipher=cipher, http=http)


def create_app(settings: Settings | None = None, container: Container | None = None) -> FastAPI:
    settings = settings or get_settings()
    settings.validate_for_runtime()
    mcp = build_mcp(lambda: app.state.container)
    mcp_starlette = mcp.streamable_http_app(streamable_http_path="/mcp", stateless_http=True, json_response=True,
                                            host="0.0.0.0")
    mcp_endpoint = next(r.endpoint for r in mcp_starlette.routes if getattr(r, "path", None) == "/mcp")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        c = app.state.container
        await c.repo.init()
        log.info("started: calendar_backend=%s db=%s", settings.calendar_backend,
                 "mongodb" if settings.mongodb_uri else "memory")
        async with mcp.session_manager.run():
            yield
        await c.http.aclose()
        await c.repo.close()

    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description="Multi-user shared Google Calendar with timezone-aware conflict detection, "
                    "alternative-slot suggestions and a Claude MCP integration.",
        lifespan=lifespan,
    )
    app.state.container = container or build_container(settings)
    app.state.mcp = mcp

    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_origin_regex=r"https://.*\.vercel\.app" if not settings.is_production else None,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Mcp-Session-Id", "Mcp-Protocol-Version"],
        expose_headers=["X-Response-Time", "Mcp-Session-Id"],
    )

    @app.middleware("http")
    async def timing(request: Request, call_next):
        t0 = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Response-Time"] = f"{(time.perf_counter() - t0) * 1000:.1f}ms"
        return response

    @app.exception_handler(CalendarError)
    async def calendar_error(_: Request, exc: CalendarError):
        return JSONResponse(status_code=exc.status_code, content={"detail": {"code": exc.code, "message": exc.message}})

    @app.exception_handler(ValidationError)
    async def validation_error(_: Request, exc: ValidationError):
        return JSONResponse(status_code=422, content={"detail": {"code": "invalid_request", "message": str(exc)}})

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException):
        detail = exc.detail if isinstance(exc.detail, dict) else {"code": "error", "message": str(exc.detail)}
        return JSONResponse(status_code=exc.status_code, content={"detail": detail}, headers=exc.headers)

    app.include_router(auth.router)
    app.include_router(events.router)
    app.include_router(account.router)

    @app.get("/", tags=["meta"])
    async def root():
        return {"service": settings.app_name, "docs": "/docs", "health": "/health", "mcp": "/mcp"}

    @app.get("/health", tags=["meta"])
    async def health():
        c = app.state.container
        return {"status": "ok", "database": "up" if await c.repo.ping() else "down",
                "calendar_backend": settings.calendar_backend, "revision": c.service.revision}

    # Remote MCP endpoint (Streamable HTTP), guarded by the user-scoped API key middleware.
    app.router.routes.append(Route("/mcp", endpoint=McpAuthMiddleware(mcp_endpoint, lambda: app.state.container)))
    return app


app = create_app()
