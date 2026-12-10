"""Database engine, session factory, and FastAPI DB dependency (SQLite & PostgreSQL)."""

from collections.abc import Generator
import importlib.util
import ssl
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db.migrations import initialize_schema

settings = get_settings()


def _normalize_postgres_url(database_url: str) -> str:
    """Normalize postgres:// scheme to postgresql://."""
    stripped = database_url.strip()
    if stripped.startswith("postgres://"):
        return "postgresql://" + stripped[len("postgres://") :]
    return stripped


def _select_postgres_driver() -> str:
    """Prefer psycopg (v3) on Linux/C-extension hosts and fall back to pure-Python pg8000."""
    if importlib.util.find_spec("psycopg") is not None:
        return "postgresql+psycopg"
    return "postgresql+pg8000"


def resolve_database_engine_config(database_url: str) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """Return (sqlalchemy_url, connect_args, engine_kwargs) for SQLite or PostgreSQL."""
    normalized = _normalize_postgres_url(database_url)
    url = make_url(normalized)

    if url.get_backend_name() == "sqlite":
        return (
            url.render_as_string(hide_password=False),
            {"check_same_thread": False, "timeout": 15},
            {},
        )

    if url.get_backend_name() == "postgresql":
        drivername = url.drivername
        if drivername == "postgresql":
            drivername = _select_postgres_driver()
            url = url.set(drivername=drivername)

        connect_args: dict[str, Any] = {}
        query = dict(url.query)
        sslmode = str(query.get("sslmode", "")).strip().lower()
        is_render_host = bool(url.host and url.host.endswith(".render.com"))

        if drivername == "postgresql+pg8000":
            # pg8000 does not accept libpq's sslmode query parameter directly; convert to ssl_context.
            if "sslmode" in query:
                url = url.difference_update_query(["sslmode"])
            if sslmode in {"require", "verify-ca", "verify-full"} or (
                not sslmode and is_render_host
            ):
                connect_args["ssl_context"] = ssl.create_default_context()
        elif drivername == "postgresql+psycopg":
            if not sslmode and is_render_host:
                connect_args["sslmode"] = "require"

        return (
            url.render_as_string(hide_password=False),
            connect_args,
            {"pool_pre_ping": True, "pool_recycle": 300},
        )

    return (
        url.render_as_string(hide_password=False),
        {},
        {"pool_pre_ping": True},
    )


engine_url, connect_args, engine_kwargs = resolve_database_engine_config(settings.database_url)

engine = create_engine(
    engine_url,
    connect_args=connect_args,
    echo=False,
    future=True,
    **engine_kwargs,
)


@event.listens_for(Engine, "connect")
def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
    """Enforce SQLite foreign key constraints and busy timeout on SQLite connections."""
    if dbapi_connection.__class__.__module__.startswith("sqlite3"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


def get_db() -> Generator[Session, None, None]:
    """Yield a database session per request and ensure cleanup."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> list[str]:
    """Initialize all database tables, constraints, and indexes."""
    return initialize_schema(engine)
