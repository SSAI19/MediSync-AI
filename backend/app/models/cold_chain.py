"""Cold-chain temperature readings ORM model."""

from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class ColdChainReading(Base):
    """Time-series temperature telemetry for cold-chain medicine batches."""

    __tablename__ = "cold_chain_readings"
    __table_args__ = (
        CheckConstraint(
            "acceptable_max_temperature > acceptable_min_temperature",
            name="ck_cold_chain_valid_range",
        ),
        Index("ix_cold_chain_batch_time", "inventory_batch_id", "recorded_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    facility_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("facilities.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    inventory_batch_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("inventory_batches.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    temperature: Mapped[float] = mapped_column(Float, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )
    acceptable_min_temperature: Mapped[float] = mapped_column(Float, nullable=False, default=2.0)
    acceptable_max_temperature: Mapped[float] = mapped_column(Float, nullable=False, default=8.0)
    sensor_status: Mapped[str] = mapped_column(String(24), nullable=False, default="ONLINE")
    alert_status: Mapped[str] = mapped_column(String(24), nullable=False, default="NORMAL", index=True)

    facility = relationship("Facility", back_populates="cold_chain_readings")
    inventory_batch = relationship("InventoryBatch", back_populates="cold_chain_readings")
