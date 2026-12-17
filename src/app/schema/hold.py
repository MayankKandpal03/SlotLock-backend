from datetime import UTC, datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from .common import Id, Input, LocalDate, Output


class HoldRequest(Input):
    court_id: Id = Field(strict=True)
    start: AwareDatetime
    end: AwareDatetime

    @field_validator("start", "end", mode="before")
    @classmethod
    def require_iso(cls, value):
        if not isinstance(value, str) or len(value) < 16 or value[10] not in "Tt ":
            raise PydanticCustomError(
                "hold_timestamp", "Use an ISO timestamp with an offset"
            )
        return value

    @model_validator(mode="after")
    def normalize_interval(self) -> Self:
        if not (2 <= self.start.year <= 9998 and 2 <= self.end.year <= 9998):
            raise PydanticCustomError(
                "hold_timestamp", "Timestamp outside supported range"
            )
        self.start = self.start.astimezone(UTC)
        self.end = self.end.astimezone(UTC)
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


SlotStatus = Literal["FREE", "HELD", "BOOKED"]


class SlotResponse(Output):
    start: datetime
    end: datetime
    status: SlotStatus
    price_paise: int


class Availability(Output):
    court_id: int
    date: LocalDate
    timezone: str
    rule_version: int
    slots: list[SlotResponse]
