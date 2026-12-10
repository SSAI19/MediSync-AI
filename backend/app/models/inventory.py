"""Inventory batch ORM model with strict non-negative quantity and date constraints."""

from datetime import date, datetime, timezone

from sqlalchemy import CheckConstraint, Date, DateTime, Float, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class InventoryBatch(Base):
    """Represents a physical batch of medicine held in a facility."""

    __tablename__ = "inventory_batches"
    __table_args__ = (
        CheckConstraint("initial_quantity >= 0", name="ck_batches_initial_qty"),
        CheckConstraint("available_quantity >= 0", name="ck_batches_available_qty"),
        CheckConstraint("reserved_quantity >= 0", name="ck_batches_reserved_qty"),
        CheckConstraint("unit_cost >= 0", name="ck_batches_unit_cost"),
        CheckConstraint("expiry_date > manufacturing_date", name="ck_batches_expiry_after_mfg"),
        CheckConstraint("received_date >= manufacturing_date", name="ck_batches_received_after_mfg"),
        Index("ix_batches_facility_medicine", "facility_id", "medicine_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    facility_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("facilities.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    medicine_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("medicines.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    batch_number: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    manufacturing_date: Mapped[date] = mapped_column(Date, nullable=False)
    expiry_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    received_date: Mapped[date] = mapped_column(Date, nullable=False)
    initial_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    available_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    reserved_quantity: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    unit_cost: Mapped[float] = mapped_column(Float, nullable=False)
    storage_location: Mapped[str] = mapped_column(String(80), nullable=False)
    batch_status: Mapped[str] = mapped_column(String(32), default="ACTIVE", nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    facility = relationship("Facility", back_populates="batches")
    medicine = relationship("Medicine", back_populates="batches")
    cold_chain_readings = relationship(
        "ColdChainReading", back_populates="inventory_batch", cascade="all, delete-orphan"
    )
    transfer_proposals = relationship("TransferProposal", back_populates="batch")
