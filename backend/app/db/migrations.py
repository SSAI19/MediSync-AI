"""Schema initialization and lightweight additive migration strategy."""

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.db.base import Base


_MIGRATION_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "transfer_proposals": [
        ("donor_stock_before", "INTEGER"),
        ("donor_stock_after", "INTEGER"),
        ("receiver_stock_before", "INTEGER"),
        ("receiver_stock_after", "INTEGER"),
        ("expiry_suitability", "VARCHAR(255)"),
        ("rejection_reasons_json", "TEXT"),
    ],
    "procurement_recommendations": [
        ("reserved_stock", "INTEGER NOT NULL DEFAULT 0"),
        ("approved_incoming_transfers", "INTEGER NOT NULL DEFAULT 0"),
        ("average_daily_consumption", "FLOAT NOT NULL DEFAULT 0.0"),
        ("forecasted_daily_demand", "FLOAT NOT NULL DEFAULT 0.0"),
        ("review_period_days", "INTEGER NOT NULL DEFAULT 14"),
        ("reorder_point", "INTEGER NOT NULL DEFAULT 0"),
        ("target_stock_level", "INTEGER NOT NULL DEFAULT 0"),
        ("stockout_risk", "VARCHAR(16) NOT NULL DEFAULT 'LOW'"),
        ("urgency", "VARCHAR(16) NOT NULL DEFAULT 'MEDIUM'"),
        ("decision_notes", "TEXT"),
        ("reviewed_by_user_id", "INTEGER"),
        ("reviewed_at", "DATETIME"),
    ],
}


def _resolve_column_ddl(col_ddl: str, dialect_name: str) -> str:
    """Translate dialect-specific DDL types for PostgreSQL compatibility."""
    if dialect_name == "postgresql" and col_ddl == "DATETIME":
        return "TIMESTAMP WITH TIME ZONE"
    return col_ddl


def initialize_schema(engine: Engine) -> list[str]:
    """Create all ORM tables, apply additive column migrations, and enable SQLite foreign keys."""
    import app.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    tables = sorted(inspector.get_table_names())
    dialect_name = engine.dialect.name

    with engine.begin() as conn:
        if dialect_name == "sqlite":
            conn.execute(text("PRAGMA foreign_keys=ON"))
        for table_name, columns in _MIGRATION_COLUMNS.items():
            if table_name not in tables:
                continue
            existing_cols = {col["name"] for col in inspector.get_columns(table_name)}
            for col_name, col_ddl in columns:
                if col_name not in existing_cols:
                    resolved_ddl = _resolve_column_ddl(col_ddl, dialect_name)
                    conn.execute(
                        text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {resolved_ddl}")
                    )

        # Normalize legacy 'PENDING' status if present in existing databases.
        if "transfer_proposals" in tables:
            conn.execute(
                text(
                    "UPDATE transfer_proposals SET approval_status = 'PENDING_APPROVAL' "
                    "WHERE approval_status = 'PENDING'"
                )
            )
        if "procurement_recommendations" in tables:
            conn.execute(
                text(
                    "UPDATE procurement_recommendations SET status = 'PENDING_APPROVAL' "
                    "WHERE status = 'PENDING'"
                )
            )

    return tables
