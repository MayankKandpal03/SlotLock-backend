from __future__ import annotations

from datetime import time

from app.core.db import Base
from sqlalchemy import CheckConstraint, ForeignKey, Integer, String, Text, Time
from sqlalchemy.orm import Mapped, mapped_column

# Match Python's str.strip() whitespace even under PostgreSQL's C locale.
_NON_WHITESPACE = (
    r"[^\u0009-\u000D\u001C-\u0020\u0085\u00A0\u1680"
    r"\u2000-\u200A\u2028\u2029\u202F\u205F\u3000]"
)


class Venue(Base):
    __tablename__ = "venues"
    __table_args__ = (
        CheckConstraint(f"name ~ '{_NON_WHITESPACE}'", name="ck_venues_name"),
        CheckConstraint(
            f"address_line ~ '{_NON_WHITESPACE}'", name="ck_venues_address_line"
        ),
        CheckConstraint(f"city ~ '{_NON_WHITESPACE}'", name="ck_venues_city"),
        CheckConstraint(
            "default_slot_duration_minutes > 0",
            name="ck_venues_slot_duration",
        ),
        CheckConstraint("base_price_paise >= 0", name="ck_venues_base_price"),
        CheckConstraint(
            "phone_number ~ '^[+][1-9][0-9]{1,14}$'",
            name="ck_venues_phone_number_e164",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    address_line: Mapped[str] = mapped_column(String(255), nullable=False)
    city: Mapped[str] = mapped_column(String(100), nullable=False)
    phone_number: Mapped[str] = mapped_column(String(16), nullable=False)
    maps_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    additional_details: Mapped[str | None] = mapped_column(Text, nullable=True)

    timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default="Asia/Kolkata"
    )
    # A closing time at or before opening falls the next day (equal means 24 hours).
    opens_at: Mapped[time] = mapped_column(Time, nullable=False)
    closes_at: Mapped[time] = mapped_column(Time, nullable=False)
    default_slot_duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    base_price_paise: Mapped[int] = mapped_column(Integer, nullable=False)
