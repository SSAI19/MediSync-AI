"""Transfer execution history ORM model."""

from datetime import date, datetime, timezone

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class TransferHistory(Base):
    """Immutable log of dispatched and received inter-facility stock transfers."""

    __tablename__ = "transfer_history"
    __table_args__ = (
        CheckConstraint("dispatched_quantity >= 0", name="ck_transfer_history_dispatched"),
        CheckConstraint("received_quantity >= 0", name="ck_transfer_history_received"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    proposal_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("transfer_proposals.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    dispatched_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    received_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dispatch_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    received_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    transfer_status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    proposal = relationship("TransferProposal", back_populates="transfer_history_entries")
