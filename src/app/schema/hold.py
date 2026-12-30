from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import Field, model_validator
from pydantic_core import PydanticCustomError

from .common import Id, Input, LocalDate, Output, Timestamp


class HoldRequest(Input):
    court_id: Id = Field(strict=True)
    start: Timestamp
    end: Timestamp

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        if self.start >= self.end:
            raise PydanticCustomError("hold_interval", "End must be after start")
        return self


class Quote(Output):
    price_paise: int
    rule_version: int
    reasons: list[str]


class HoldResponse(Output):
    hold_id: UUID
    expires_at: datetime
    quote: Quote


SlotStatus = Literal["FREE", "HELD", "BOOKED", "CLOSED"]


class SlotResponse(Output):
    start: datetime
    end: datetime
    status: SlotStatus
    held_until: datetime | None = None
    price_paise: int


class Availability(Output):
    court_id: int
    date: LocalDate
    timezone: str
    rule_version: int
    slots: list[SlotResponse]


class ActiveHold(HoldResponse):
    venue_id: int
    court_id: int
    personal: bool
    start: datetime
    end: datetime
