import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.auth import DbSession
from app.config import get_settings
from app.db import init_db
from app.onboarding import render_brand_skill_markdown
from app.routers.admin import router as admin_router
from app.routers.auth import router as auth_router
from app.routers.employee import router as employee_router
from app.routers.voice_preview import router as voice_preview_router
from app.schemas import HealthResponse


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    init_db()
    yield


app = FastAPI(
    title="B2B Company Brand API",
    description="Multi-tenant B2B API for managing company brand guidelines, logos, and scoped employee tokens.",
    version="1.0.0",
    lifespan=lifespan,
)

settings = get_settings()
allowed_origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next) -> Response:
    if (
        request.method == "GET"
        and request.url.path == "/"
        and os.environ.get("VOICE_PREVIEW_DEFAULT_ROOT") == "1"
    ):
        return RedirectResponse(url="/preview/voice", status_code=307)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


@app.get("/health", response_model=HealthResponse, tags=["System"])
def health_check(session: DbSession) -> HealthResponse:
    try:
        session.exec(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database connection failed",
        ) from exc

    return HealthResponse(status="ok", database="connected")


@app.get(
    "/skills/BRAND.md",
    response_class=PlainTextResponse,
    tags=["Onboarding"],
)
def get_brand_skill() -> PlainTextResponse:
    cfg = get_settings()
    content = render_brand_skill_markdown(
        public_api_url=cfg.public_api_url,
        public_mcp_url=cfg.public_mcp_url,
    )
    return PlainTextResponse(content=content, media_type="text/markdown; charset=utf-8")


app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(employee_router)
app.include_router(voice_preview_router)

# Frontend (landing page + dashboard). Mounted last so API routes take precedence.
app.mount(
    "/",
    StaticFiles(directory=Path(__file__).parent / "static", html=True),
    name="frontend",
)
