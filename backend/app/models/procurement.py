"""Procurement recommendations ORM model."""

from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class ProcurementRecommendation(Base):
    """Purchase order suggestion for replenishing facility inventory."""

    __tablename__ = "procurement_recommendations"
    __table_args__ = (
        CheckConstraint("current_stock >= 0", name="ck_procure_current_stock"),
        CheckConstraint("incoming_stock >= 0", name="ck_procure_incoming_stock"),
        CheckConstraint("forecasted_demand >= 0", name="ck_procure_forecasted_demand"),
        CheckConstraint("suggested_quantity > 0", name="ck_procure_suggested_qty"),
        CheckConstraint("supplier_lead_time >= 1", name="ck_procure_lead_time"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    facility_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("facilities.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    medicine_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("medicines.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    current_stock: Mapped[int] = mapped_column(Integer, nullable=False)
    reserved_stock: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    incoming_stock: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    approved_incoming_transfers: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    average_daily_consumption: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    forecasted_daily_demand: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    forecasted_demand: Mapped[float] = mapped_column(Float, nullable=False)
    review_period_days: Mapped[int] = mapped_column(Integer, nullable=False, default=14)
    reorder_point: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    target_stock_level: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    suggested_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    supplier_lead_time: Mapped[int] = mapped_column(Integer, nullable=False)
    stockout_risk: Mapped[str] = mapped_column(String(16), nullable=False, default="LOW")
    urgency: Mapped[str] = mapped_column(String(16), nullable=False, default="MEDIUM", index=True)
    recommendation_reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING_APPROVAL", index=True)
    decision_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    facility = relationship("Facility", back_populates="procurement_recommendations")
    medicine = relationship("Medicine", back_populates="procurement_recommendations")
    reviewed_by = relationship("User")
