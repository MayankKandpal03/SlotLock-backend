from __future__ import annotations

from app.core.db import Base
from sqlalchemy import CheckConstraint, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column


from .venue import _NON_WHITESPACE


class Court(Base):
    """One physical playing space within a venue."""

    __tablename__ = "courts"
    __table_args__ = (
        CheckConstraint(f"name ~ '{_NON_WHITESPACE}'", name="ck_courts_name"),
        CheckConstraint("max_players > 0", name="ck_courts_max_players"),
        CheckConstraint("slot_duration_minutes > 0", name="ck_courts_slot_duration"),
        CheckConstraint("base_price_paise >= 0", name="ck_courts_base_price"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    venue_id: Mapped[int] = mapped_column(
        ForeignKey("venues.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    max_players: Mapped[int] = mapped_column(Integer, nullable=False)

    # NULL inherits the venue default. A price of zero is an explicit free slot.
    slot_duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    base_price_paise: Mapped[int | None] = mapped_column(Integer, nullable=True)
