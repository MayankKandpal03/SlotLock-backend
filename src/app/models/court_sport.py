from __future__ import annotations

from app.core.db import Base
from sqlalchemy import CheckConstraint, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column


class CourtSport(Base):
    """One sport offered on a physical court."""

    __tablename__ = "court_sports"
    __table_args__ = (
        CheckConstraint(
            "sport = lower(sport) AND sport ~ '^[^[:space:]]+( [^[:space:]]+)*$'",
            name="ck_court_sports_sport",
        ),
    )

    court_id: Mapped[int] = mapped_column(
        ForeignKey("courts.id", ondelete="CASCADE"), primary_key=True
    )
    sport: Mapped[str] = mapped_column(String(64), primary_key=True)
