"""Inter-facility transfer proposals ORM model."""

from datetime import date, datetime, timezone

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class TransferProposal(Base):
    """Represents a proposed inter-facility medicine transfer with approval workflow."""

    __tablename__ = "transfer_proposals"
    __table_args__ = (
        CheckConstraint("proposed_quantity > 0", name="ck_transfer_proposals_qty_positive"),
        CheckConstraint("transport_duration_days >= 0", name="ck_transfer_proposals_duration"),
        CheckConstraint(
            "source_facility_id != destination_facility_id",
            name="ck_transfer_proposals_distinct_facilities",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    source_facility_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("facilities.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    destination_facility_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("facilities.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    medicine_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("medicines.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    batch_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("inventory_batches.id", ondelete="SET NULL"), nullable=True, index=True
    )
    proposed_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    transport_duration_days: Mapped[int] = mapped_column(Integer, nullable=False)
    estimated_arrival_date: Mapped[date] = mapped_column(Date, nullable=False)
    recommendation_reason: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[str] = mapped_column(String(24), nullable=False, default="MEDIUM", index=True)
    approval_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="PENDING_APPROVAL", index=True
    )
    donor_stock_before: Mapped[int | None] = mapped_column(Integer, nullable=True)
    donor_stock_after: Mapped[int | None] = mapped_column(Integer, nullable=True)
    receiver_stock_before: Mapped[int | None] = mapped_column(Integer, nullable=True)
    receiver_stock_after: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expiry_suitability: Mapped[str | None] = mapped_column(String(255), nullable=True)
    rejection_reasons_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    source_facility = relationship("Facility", foreign_keys=[source_facility_id])
    destination_facility = relationship("Facility", foreign_keys=[destination_facility_id])
    medicine = relationship("Medicine", back_populates="transfer_proposals")
    batch = relationship("InventoryBatch", back_populates="transfer_proposals")
    transfer_history_entries = relationship(
        "TransferHistory", back_populates="proposal", cascade="all, delete-orphan"
    )
