"""Medicine catalog ORM model."""

from datetime import datetime, timezone

from sqlalchemy import Boolean, CheckConstraint, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Medicine(Base):
    """Represents a standardized pharmaceutical product tracked across facilities."""

    __tablename__ = "medicines"
    __table_args__ = (
        CheckConstraint("minimum_stock_level >= 0", name="ck_medicines_min_stock"),
        CheckConstraint("safety_stock_level >= 0", name="ck_medicines_safety_stock"),
        CheckConstraint("standard_supplier_lead_time >= 1", name="ck_medicines_lead_time"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    medicine_code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    medicine_name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    generic_name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    dosage_form: Mapped[str] = mapped_column(String(60), nullable=False)
    strength: Mapped[str] = mapped_column(String(60), nullable=False)
    unit_of_measure: Mapped[str] = mapped_column(String(40), nullable=False)
    requires_cold_chain: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    minimum_stock_level: Mapped[int] = mapped_column(Integer, nullable=False)
    safety_stock_level: Mapped[int] = mapped_column(Integer, nullable=False)
    standard_supplier_lead_time: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    batches = relationship("InventoryBatch", back_populates="medicine", cascade="all, delete-orphan")
    consumption_records = relationship(
        "ConsumptionRecord", back_populates="medicine", cascade="all, delete-orphan"
    )
    incoming_shipments = relationship(
        "IncomingShipment", back_populates="medicine", cascade="all, delete-orphan"
    )
    transfer_proposals = relationship(
        "TransferProposal", back_populates="medicine", cascade="all, delete-orphan"
    )
    procurement_recommendations = relationship(
        "ProcurementRecommendation", back_populates="medicine", cascade="all, delete-orphan"
    )
    notifications = relationship("Notification", back_populates="medicine")
