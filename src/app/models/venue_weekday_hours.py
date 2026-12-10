from __future__ import annotations

from datetime import time

from sqlalchemy import CheckConstraint, ForeignKey, Integer, Time
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class VenueWeekdayHours(Base):
    """Override venue-local hours for one weekday. Omitted weekdays inherit venue hours."""

    __tablename__ = "venue_weekday_hours"
    __table_args__ = (
        CheckConstraint("weekday BETWEEN 0 AND 6", name="ck_venue_weekday_hours_weekday"),
        CheckConstraint(
            "(opens_at IS NULL) = (closes_at IS NULL)",
            name="ck_venue_weekday_hours_time_pair",
        ),
    )

    venue_id: Mapped[int] = mapped_column(
        ForeignKey("venues.id", ondelete="CASCADE"), primary_key=True
    )
    # Monday is 0. Both times NULL means closed for this weekday.
    weekday: Mapped[int] = mapped_column(Integer, primary_key=True)
    # As with venue defaults, an earlier closing time is overnight and equal times span 24 hours.
    opens_at: Mapped[time | None] = mapped_column(Time, nullable=True)
    closes_at: Mapped[time | None] = mapped_column(Time, nullable=True)
