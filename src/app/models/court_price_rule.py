from __future__ import annotations

from sqlalchemy import CheckConstraint, ForeignKey, Integer, func
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class CourtPriceRule(Base):
    """Price per slot for a recurring window in the venue's local timezone."""

    __tablename__ = "court_price_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    court_id: Mapped[int] = mapped_column(
        ForeignKey("courts.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Monday is 0. A window that crosses midnight uses one row on each day.
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)
    start_minute: Mapped[int] = mapped_column(Integer, nullable=False)
    end_minute: Mapped[int] = mapped_column(Integer, nullable=False)
    price_paise: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        CheckConstraint("weekday BETWEEN 0 AND 6", name="ck_court_price_rules_weekday"),
        CheckConstraint(
            "0 <= start_minute AND start_minute < end_minute AND end_minute <= 1440",
            name="ck_court_price_rules_window",
        ),
        CheckConstraint("price_paise >= 0", name="ck_court_price_rules_price"),
        ExcludeConstraint(
            (court_id, "="),
            (weekday, "="),
            (func.int4range(start_minute, end_minute), "&&"),
            using="gist",
            name="ex_court_price_rules_no_overlap",
        ),
    )
