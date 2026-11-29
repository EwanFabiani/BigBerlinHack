from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.auth import DbSession
from app.config import get_settings
from app.db import init_db
from app.onboarding import render_brand_skill_markdown
from app.routers.admin import router as admin_router
from app.routers.analytics import router as analytics_router
from app.routers.assets import router as assets_router
from app.routers.auth import router as auth_router
from app.routers.employee import router as employee_router
from app.routers.employee_onboarding import router as employee_onboarding_router
from app.routers.onboarding import router as onboarding_router
from app.routers.voice_onboarding import router as voice_onboarding_router
from app.routers.workspace_files import router as workspace_files_router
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

# Dev-friendly CORS so the frontend also works when opened from another origin.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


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
    settings = get_settings()
    content = render_brand_skill_markdown(
        public_api_url=settings.public_api_url,
        public_mcp_url=settings.public_mcp_url,
    )
    return PlainTextResponse(content=content, media_type="text/markdown; charset=utf-8")


app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(assets_router)
app.include_router(employee_router)
app.include_router(employee_onboarding_router)
app.include_router(onboarding_router)
app.include_router(voice_onboarding_router)
app.include_router(workspace_files_router)
app.include_router(analytics_router)

_STATIC_DIR = Path(__file__).parent / "static"


@app.get("/onboarding", include_in_schema=False)
@app.get("/onboarding/", include_in_schema=False)
def onboarding_page() -> FileResponse:
    return FileResponse(_STATIC_DIR / "onboarding.html")


@app.get("/employee-onboarding", include_in_schema=False)
@app.get("/employee-onboarding/", include_in_schema=False)
def employee_onboarding_page() -> FileResponse:
    return FileResponse(_STATIC_DIR / "employee-onboarding.html")


# Frontend (landing page + dashboard). Mounted last so API routes take precedence.
app.mount(
    "/",
    StaticFiles(directory=_STATIC_DIR, html=True),
    name="frontend",
)
