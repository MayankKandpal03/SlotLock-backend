from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSTZRANGE, ExcludeConstraint, Range
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base

Channel = Literal["app", "call", "whatsapp", "walkin"]
BookingStatus = Literal["CONFIRMED", "CANCELLED"]


def slot_bounds(during: Range[datetime]) -> tuple[datetime, datetime]:
    if during.lower is None or during.upper is None:
        raise ValueError("Unbounded court interval")
    return during.lower, during.upper


def _slot_constraints():
    return (
        ForeignKeyConstraint(
            ["venue_id", "court_id"], ["courts.venue_id", "courts.id"]
        ),
        ForeignKeyConstraint(
            ["venue_id", "rule_version"], ["rulesets.venue_id", "rulesets.version"]
        ),
        CheckConstraint("price_paise >= 0"),
        CheckConstraint(
            "NOT isempty(during) AND lower_inc(during) AND NOT upper_inc(during) "
            "AND NOT lower_inf(during) AND NOT upper_inf(during)"
        ),
    )


class HoldReceipt(Base):
    __tablename__ = "hold_receipts"
    __table_args__ = (
        *_slot_constraints(),
        Index("ix_hold_court_expiry", "court_id", "expires_at"),
        Index("ix_hold_user_expiry", "user_id", "expires_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    is_personal: Mapped[bool]
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    venue_id: Mapped[int]
    court_id: Mapped[int]
    during: Mapped[Range[datetime]] = mapped_column(TSTZRANGE)
    rule_version: Mapped[int]
    price_paise: Mapped[int]
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class Booking(Base):
    __tablename__ = "bookings"
    __table_args__ = (
        *_slot_constraints(),
        UniqueConstraint("hold_id", name="uq_booking_hold"),
        ExcludeConstraint(
            ("court_id", "="),
            ("during", "&&"),
            where=text("status = 'CONFIRMED'"),
            using="gist",
            name="no_overlap",
        ),
        CheckConstraint(
            "(channel = 'app' AND user_id IS NOT NULL AND customer_name IS NULL AND customer_phone IS NULL) OR "
            "(channel IN ('walkin', 'call', 'whatsapp') AND user_id IS NULL AND customer_name IS NOT NULL AND customer_phone IS NOT NULL)",
            name="booking_customer",
        ),
        CheckConstraint(
            "(status = 'CONFIRMED' AND cancelled_at IS NULL AND refund_paise IS NULL) OR "
            "(status = 'CANCELLED' AND cancelled_at IS NOT NULL AND refund_paise IS NOT NULL AND refund_paise BETWEEN 0 AND price_paise)",
            name="booking_refund",
        ),
        Index("ix_booking_user_page", "user_id", "created_at", "id"),
        Index("ix_booking_venue_page", "venue_id", "created_at", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    hold_id: Mapped[UUID]
    venue_id: Mapped[int]
    court_id: Mapped[int]
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    customer_name: Mapped[str | None] = mapped_column(String(100))
    customer_phone: Mapped[str | None] = mapped_column(String(16))
    during: Mapped[Range[datetime]] = mapped_column(TSTZRANGE)
    status: Mapped[BookingStatus] = mapped_column(String(10))
    channel: Mapped[Channel] = mapped_column(String(10))
    price_paise: Mapped[int]
    refund_paise: Mapped[int | None]
    rule_version: Mapped[int]
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def start(self) -> datetime:
        return slot_bounds(self.during)[0]

    @property
    def end(self) -> datetime:
        return slot_bounds(self.during)[1]


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    response_code: Mapped[int]
    response_body: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
