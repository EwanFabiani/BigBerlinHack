from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.adapters.brand_sync import (
    BrandSyncAdapter,
    CentralApiBrandSyncAdapter,
    LocalStubBrandSyncAdapter,
)
from app.api.routes import router as api_router
from app.config import Settings, get_settings
from app.db import Database
from app.ingestion.connectors import ConnectorRegistry
from app.pipeline.evaluator import BrandSignalEvaluator
from app.scheduler import CycleScheduler
from app.services.cycle_runner import CycleRunner
from app.services.governance import GovernanceService


def _resolve_frontend_dist() -> Path:
    return Path(__file__).resolve().parents[2] / "frontend" / "dist"


def create_app(
    settings: Settings | None = None,
    *,
    brand_sync_adapter: BrandSyncAdapter | None = None,
) -> FastAPI:
    """Create and configure the Brand Updating FastAPI application."""
    resolved_settings = settings or get_settings()
    db = Database(resolved_settings.resolved_db_path)
    db.initialize()

    adapter: BrandSyncAdapter
    if brand_sync_adapter is not None:
        adapter = brand_sync_adapter
    elif resolved_settings.brand_api_url and resolved_settings.brand_api_token:
        adapter = CentralApiBrandSyncAdapter(
            resolved_settings.brand_api_url, resolved_settings.brand_api_token
        )
    else:
        adapter = LocalStubBrandSyncAdapter(db)
    registry = ConnectorRegistry(resolved_settings)
    evaluator = BrandSignalEvaluator(resolved_settings)
    governance = GovernanceService(db, adapter)
    cycle_runner = CycleRunner(db, adapter, registry, evaluator, governance)
    scheduler = CycleScheduler(
        cycle_runner,
        interval_minutes=resolved_settings.cycle_interval_minutes,
        enabled=resolved_settings.cycle_scheduler_enabled,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await scheduler.start()
        try:
            yield
        finally:
            await scheduler.stop()

    app = FastAPI(
        title="Brand Updating Subsystem",
        version="0.1.0",
        lifespan=lifespan,
    )

    cors_origins = [
        origin.strip()
        for origin in resolved_settings.cors_origins.split(",")
        if origin.strip() and origin.strip() != "*"
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Accept",
            "Origin",
            "X-Requested-With",
            "X-Webhook-Secret",
            "X-Hub-Signature-256",
        ],
    )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next: Any) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        return response
    app.state.settings = resolved_settings
    app.state.db = db
    app.state.adapter = adapter
    app.state.registry = registry
    app.state.evaluator = evaluator
    app.state.governance = governance
    app.state.cycle_runner = cycle_runner
    app.state.scheduler = scheduler

    app.include_router(api_router)

    dist_dir = _resolve_frontend_dist()
    index_file = dist_dir / "index.html"
    if dist_dir.is_dir() and index_file.is_file():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        dist_root = dist_dir.resolve()

        @app.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa(full_path: str) -> FileResponse:
            if full_path == "api" or full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not found")
            if full_path:
                candidate = (dist_root / full_path).resolve()
                if candidate.is_relative_to(dist_root) and candidate.is_file():
                    return FileResponse(candidate)
            return FileResponse(index_file)

    return app


def __getattr__(name: str) -> Any:
    if name == "app":
        instance = create_app()
        globals()["app"] = instance
        return instance
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
