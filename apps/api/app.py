from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.engine import Engine

from apps.api.errors import APIError, register_exception_handlers
from apps.api.router import router as v1_router
from packages.core.config import BASE_DIR, Settings, load_settings
from packages.core.db.engine import build_session_factory, create_db_engine
from packages.core.logging import configure_logging
from packages.core.storage import ArtifactStorage, LocalArtifactStorage


def create_app(
    settings: Settings | None = None,
    *,
    engine: Engine | None = None,
    storage: ArtifactStorage | None = None,
) -> FastAPI:
    """Application factory creating a FastAPI instance with zero global run state."""
    cfg = settings or load_settings()
    configure_logging(log_dir=cfg.log_dir, log_level=cfg.log_level)

    owns_engine = engine is None
    db_engine = engine or create_db_engine(cfg.database_url)
    session_factory = build_session_factory(db_engine)
    artifact_storage = storage or LocalArtifactStorage(cfg.artifact_root)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if owns_engine:
                db_engine.dispose()

    application = FastAPI(
        title="AutoTestAI API",
        version="0.2.0",
        openapi_url="/api/v1/openapi.json",
        docs_url="/docs",
        lifespan=lifespan,
    )
    application.state.settings = cfg
    application.state.engine = db_engine
    application.state.session_factory = session_factory
    application.state.storage = artifact_storage

    register_exception_handlers(application)
    application.include_router(v1_router)

    static_path = BASE_DIR / "static"
    static_path.mkdir(exist_ok=True)
    cfg.output_dir.mkdir(parents=True, exist_ok=True)
    application.mount("/static", StaticFiles(directory=static_path), name="static")
    application.mount("/output", StaticFiles(directory=cfg.output_dir), name="output")

    @application.get("/", response_class=HTMLResponse, include_in_schema=False)
    def read_root() -> FileResponse:
        index_file = static_path / "index.html"
        if not index_file.exists():
            raise APIError(404, "not_found", "index.html not found")
        return FileResponse(index_file)

    return application
