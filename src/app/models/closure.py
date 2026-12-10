from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class Closure(Base):
    """A venue or court closure covering [starts_at, ends_at)."""

    __tablename__ = "closures"
    __table_args__ = (
        CheckConstraint(
            "(venue_id IS NULL) <> (court_id IS NULL)", name="ck_closures_one_target"
        ),
        CheckConstraint("starts_at < ends_at", name="ck_closures_interval"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    venue_id: Mapped[int | None] = mapped_column(
        ForeignKey("venues.id", ondelete="CASCADE")
    )
    court_id: Mapped[int | None] = mapped_column(
        ForeignKey("courts.id", ondelete="CASCADE")
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
