"""Healthcare facility ORM model."""

from datetime import datetime, timezone

from sqlalchemy import Boolean, CheckConstraint, DateTime, Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Facility(Base):
    """Represents a hospital, clinic, or regional health hub in the network."""

    __tablename__ = "facilities"
    __table_args__ = (
        CheckConstraint("latitude BETWEEN -90 AND 90", name="ck_facilities_latitude"),
        CheckConstraint("longitude BETWEEN -180 AND 180", name="ck_facilities_longitude"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    facility_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    facility_name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    facility_type: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    address: Mapped[str] = mapped_column(String(255), nullable=False)
    city: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    state: Mapped[str] = mapped_column(String(80), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    contact_person: Mapped[str] = mapped_column(String(120), nullable=False)
    contact_number: Mapped[str] = mapped_column(String(40), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    users = relationship("User", back_populates="facility")
    batches = relationship("InventoryBatch", back_populates="facility", cascade="all, delete-orphan")
    consumption_records = relationship(
        "ConsumptionRecord", back_populates="facility", cascade="all, delete-orphan"
    )
    incoming_shipments = relationship(
        "IncomingShipment", back_populates="facility", cascade="all, delete-orphan"
    )
    procurement_recommendations = relationship(
        "ProcurementRecommendation", back_populates="facility", cascade="all, delete-orphan"
    )
    cold_chain_readings = relationship(
        "ColdChainReading", back_populates="facility", cascade="all, delete-orphan"
    )
    notifications = relationship(
        "Notification", back_populates="facility", cascade="all, delete-orphan"
    )
