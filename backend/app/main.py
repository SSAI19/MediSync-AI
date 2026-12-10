"""FastAPI application entry point for MediSync AI."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.db.seed import seed_database
from app.db.session import SessionLocal, init_db


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Initialize database schema and optional startup seeding."""
    settings = get_settings()
    init_db()
    if settings.seed_on_startup:
        db = SessionLocal()
        try:
            seed_database(db)
        finally:
            db.close()
    yield


def create_application() -> FastAPI:
    """Create and configure the FastAPI instance."""
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Healthcare medicine supply-chain intelligence platform API",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)
    app.include_router(api_router, prefix="/api")
    app.include_router(api_router, prefix=settings.api_v1_prefix, include_in_schema=False)

    @app.get("/", tags=["Root"])
    def root() -> dict[str, str]:
        return {
            "app": settings.app_name,
            "version": settings.app_version,
            "docs": "/docs",
            "health": "/api/health",
        }

    return app


app = create_application()
