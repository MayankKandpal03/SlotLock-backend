from datetime import UTC, datetime
from typing import Literal, Self
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from ..model.booking import BookingStatus, Channel
from .common import Id, Input, LocalDate, Name, Output, PageRequest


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
                raise PydanticCustomError(
                    "booking_app_contact", "App bookings use the holder's account"
                )
        elif not self.customer_name or not self.customer_phone:
            raise PydanticCustomError(
                "booking_contact_required",
                "A customer name and phone are required for this channel",
            )
        return self


class BookingFilters(PageRequest):
    mine: bool = False
    period: Literal["upcoming", "past"] | None = None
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

    @field_validator("start", "end")
    @classmethod
    def ist_slot(cls, value: datetime) -> datetime:
        return value.astimezone(ZoneInfo("Asia/Kolkata"))

    @field_validator("created_at", "cancelled_at")
    @classmethod
    def utc_timestamp(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(UTC) if value else None


class BookingPage(Output):
    items: list[BookingResponse]
    next_cursor: str | None
