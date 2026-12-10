"""Tests for Render & PostgreSQL deployment configuration, migrations, and safe seeding."""

import ssl
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.migrations import _resolve_column_ddl, initialize_schema
from app.db.seed import seed_database
from app.db.session import resolve_database_engine_config


def test_settings_normalizes_postgres_url_and_comma_cors_origins():
    cfg = Settings(
        _env_file=None,
        app_env="production",
        secret_key="x" * 40,
        database_url="postgres://user:pass@dpg-123.oregon-postgres.render.com:5432/medisync",
        cors_origins="https://medisync-frontend.onrender.com/, https://custom.example.org ",
        seed_on_startup=False,
    )
    assert (
        cfg.database_url
        == "postgresql://user:pass@dpg-123.oregon-postgres.render.com:5432/medisync"
    )
    assert cfg.cors_origins == [
        "https://medisync-frontend.onrender.com",
        "https://custom.example.org",
    ]


def test_settings_rejects_wildcard_cors_in_production():
    with pytest.raises(ValueError, match="Wildcard CORS origins"):
        Settings(
            _env_file=None,
            app_env="production",
            secret_key="x" * 40,
            cors_origins="https://medisync-frontend.onrender.com,*",
            seed_on_startup=False,
        )


def test_resolve_database_engine_config_sqlite():
    url, connect_args, engine_kwargs = resolve_database_engine_config(
        "sqlite:///./medisync.db"
    )
    assert url == "sqlite:///./medisync.db"
    assert connect_args == {"check_same_thread": False, "timeout": 15}
    assert engine_kwargs == {}


def test_resolve_database_engine_config_postgres_pg8000_ssl(monkeypatch):
    monkeypatch.setattr("app.db.session._select_postgres_driver", lambda: "postgresql+pg8000")

    url, connect_args, engine_kwargs = resolve_database_engine_config(
        "postgres://user:secret@dpg-abc.oregon-postgres.render.com/medisync?sslmode=require"
    )
    assert url == "postgresql+pg8000://user:secret@dpg-abc.oregon-postgres.render.com/medisync"
    assert isinstance(connect_args.get("ssl_context"), ssl.SSLContext)
    assert engine_kwargs == {"pool_pre_ping": True, "pool_recycle": 300}

    disabled_url, disabled_args, _ = resolve_database_engine_config(
        "postgresql://user:secret@localhost:5432/medisync?sslmode=disable"
    )
    assert disabled_url == "postgresql+pg8000://user:secret@localhost:5432/medisync"
    assert disabled_args == {}


def test_resolve_database_engine_config_postgres_psycopg_ssl(monkeypatch):
    monkeypatch.setattr("app.db.session._select_postgres_driver", lambda: "postgresql+psycopg")

    url, connect_args, engine_kwargs = resolve_database_engine_config(
        "postgres://user:secret@dpg-abc.oregon-postgres.render.com/medisync"
    )
    assert url == "postgresql+psycopg://user:secret@dpg-abc.oregon-postgres.render.com/medisync"
    assert connect_args == {"sslmode": "require"}
    assert engine_kwargs == {"pool_pre_ping": True, "pool_recycle": 300}


def test_migration_ddl_resolution_for_sqlite_and_postgres():
    assert _resolve_column_ddl("DATETIME", "sqlite") == "DATETIME"
    assert _resolve_column_ddl("DATETIME", "postgresql") == "TIMESTAMP WITH TIME ZONE"
    assert _resolve_column_ddl("TEXT", "postgresql") == "TEXT"


def test_initialize_schema_skips_sqlite_pragma_on_postgres(monkeypatch):
    executed_sql: list[str] = []

    class DummyConn:
        def execute(self, statement):
            executed_sql.append(str(statement))

    class DummyCtx:
        def __enter__(self):
            return DummyConn()

        def __exit__(self, exc_type, exc, tb):
            return False

    fake_engine = MagicMock()
    fake_engine.dialect.name = "postgresql"
    fake_engine.begin.return_value = DummyCtx()

    fake_inspector = MagicMock()
    fake_inspector.get_table_names.return_value = [
        "procurement_recommendations",
        "transfer_proposals",
    ]
    fake_inspector.get_columns.return_value = []

    monkeypatch.setattr("app.db.migrations.Base.metadata.create_all", lambda bind: None)
    monkeypatch.setattr("app.db.migrations.inspect", lambda engine: fake_inspector)

    tables = initialize_schema(fake_engine)
    assert tables == ["procurement_recommendations", "transfer_proposals"]
    assert not any("PRAGMA" in stmt for stmt in executed_sql)
    assert any("TIMESTAMP WITH TIME ZONE" in stmt for stmt in executed_sql)


def test_production_manual_seed_requires_explicit_flag_and_strong_password(
    tmp_path, monkeypatch
):
    db_file = tmp_path / "prod_seed_test.db"
    engine = create_engine(f"sqlite:///{db_file.as_posix()}", future=True)
    import app.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "z" * 40)
    monkeypatch.setenv("SEED_ON_STARTUP", "false")
    get_settings.cache_clear()
    try:
        with SessionFactory() as db:
            with pytest.raises(RuntimeError, match="disabled in production"):
                seed_database(db, demo_password="UniqueStrongProdDemo#987")

            with pytest.raises(RuntimeError, match="non-placeholder"):
                seed_database(
                    db,
                    demo_password="MediSyncDemo!2026",
                    allow_production_manual_seed=True,
                )

            assert (
                seed_database(
                    db,
                    demo_password="UniqueStrongProdDemo#987",
                    allow_production_manual_seed=True,
                )
                is True
            )
            assert (
                seed_database(
                    db,
                    demo_password="UniqueStrongProdDemo#987",
                    allow_production_manual_seed=True,
                )
                is False
            )
    finally:
        get_settings.cache_clear()
