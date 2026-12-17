from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from ..model import Booking
from .common import Id, Input, LocalDate, Name, Output, PageRequest

Channel = Literal["app", "call", "whatsapp", "walkin"]
BookingStatus = Literal["CONFIRMED", "CANCELLED"]


class ConfirmRequest(Input):
    hold_id: UUID
    channel: Channel
    customer_name: Name | None = Field(default=None, repr=False)
    customer_phone: str | None = Field(
        default=None, pattern=r"^\+?[0-9]{10,15}$", repr=False
    )

    @model_validator(mode="after")
    def check_customer(self) -> Self:
        if self.channel == "app":
            if self.customer_name is not None or self.customer_phone is not None:
                raise ValueError("App bookings use the holder's account")
        elif not self.customer_name or not self.customer_phone:
            raise ValueError("A customer name and phone are required for this channel")
        return self


class BookingFilters(PageRequest):
    venue_id: Id | None = None
    court_id: Id | None = None
    date: LocalDate | None = None
    status: BookingStatus | None = None


class BookingResponse(Output):
    id: int
    venue_id: int
    court_id: int
    user_id: int | None
    customer_name: str | None = Field(repr=False)
    customer_phone: str | None = Field(repr=False)
    start: datetime
    end: datetime
    status: BookingStatus
    channel: Channel
    price_paise: int
    refund_paise: int | None
    rule_version: int
    created_by: int
    created_at: datetime
    cancelled_at: datetime | None

    @classmethod
    def from_booking(cls, row: Booking) -> Self:
        return cls(
            id=row.id,
            venue_id=row.venue_id,
            court_id=row.court_id,
            user_id=row.user_id,
            customer_name=row.customer_name,
            customer_phone=row.customer_phone,
            start=row.during.lower,
            end=row.during.upper,
            status=row.status,
            channel=row.channel,
            price_paise=row.price_paise,
            refund_paise=row.refund_paise,
            rule_version=row.rule_version,
            created_by=row.created_by,
            created_at=row.created_at,
            cancelled_at=row.cancelled_at,
        )


class BookingPage(Output):
    items: list[BookingResponse]
    next_cursor: str | None
