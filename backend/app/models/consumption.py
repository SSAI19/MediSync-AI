"""Historical consumption records ORM model."""

from datetime import date, datetime, timezone

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class ConsumptionRecord(Base):
    """Daily medicine consumption log per facility and medicine."""

    __tablename__ = "consumption_records"
    __table_args__ = (
        CheckConstraint("quantity_consumed >= 0", name="ck_consumption_qty_non_negative"),
        UniqueConstraint(
            "facility_id",
            "medicine_id",
            "consumption_date",
            name="uq_consumption_facility_medicine_date",
        ),
        Index("ix_consumption_fac_med_date", "facility_id", "medicine_id", "consumption_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    facility_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("facilities.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    medicine_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("medicines.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    consumption_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    quantity_consumed: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    facility = relationship("Facility", back_populates="consumption_records")
    medicine = relationship("Medicine", back_populates="consumption_records")
