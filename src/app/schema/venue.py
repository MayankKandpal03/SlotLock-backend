from datetime import datetime, time
from typing import Self

from pydantic import Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from .common import Id, Input, Name, Output, PageRequest, Timestamp


class VenueFilters(PageRequest):
    mine: bool = False


class VenueRequest(Input):
    name: Name
    address: str = Field(min_length=1, max_length=300, pattern=r"^[^\x00-\x1f]+$")

    @field_validator("address", mode="before")
    @classmethod
    def strip_address(cls, value):
        return value.strip() if isinstance(value, str) else value


class CourtRequest(Input):
    name: Name
    sport: Name = Field(max_length=50)
    slot_minutes: int = Field(strict=True, ge=1, le=1439)
    opens_at: time = Field(examples=["06:00"])
    closes_at: time = Field(examples=["23:00"])

    @field_validator("opens_at", "closes_at", mode="before")
    @classmethod
    def local_clock(cls, value):
        if not isinstance(value, str) or ":" not in value:
            raise PydanticCustomError("court_local_time", "Supply a local time")
        return value

    @model_validator(mode="after")
    def check_hours(self) -> Self:
        for value in (self.opens_at, self.closes_at):
            if value.tzinfo or value.second or value.microsecond:
                raise PydanticCustomError(
                    "court_local_time", "Use local times in whole minutes"
                )
        minutes = (
            (self.closes_at.hour - self.opens_at.hour) * 60
            + self.closes_at.minute
            - self.opens_at.minute
        )
        if minutes < self.slot_minutes:
            raise PydanticCustomError(
                "court_hours", "Opening hours must fit at least one slot"
            )
        return self


class StaffRequest(Input):
    user_id: Id = Field(strict=True)


class StaffResponse(Output):
    venue_id: int
    user_id: int
    accepted_at: datetime | None


class StaffMember(StaffResponse):
    username: str


class StaffInvitation(Output):
    venue_id: int
    name: str
    address: str


class ClosureRequest(Input):
    court_id: Id | None = Field(default=None, strict=True)
    start: Timestamp | None = None
    end: Timestamp | None = None

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        if (self.start is None) != (self.end is None) or (
            self.start and self.end and self.start >= self.end
        ):
            raise PydanticCustomError(
                "closure_range", "Enter both times with the end after the start"
            )
        if self.start is not None and "court_id" not in self.model_fields_set:
            raise PydanticCustomError(
                "closure_range",
                "Choose a court or send court_id as null for all courts",
            )
        return self


class ClosureResponse(Output):
    id: int
    venue_id: int
    court_id: int | None
    start: datetime | None
    end: datetime | None


class VenueResponse(Output):
    id: int
    owner_id: int
    name: str
    address: str
    timezone: str
    created_at: datetime


class CourtResponse(Output):
    id: int
    venue_id: int
    name: str
    sport: str
    slot_minutes: int
    opens_at: time
    closes_at: time


class VenueDetail(VenueResponse):
    courts: list[CourtResponse]


class VenuePage(Output):
    items: list[VenueResponse]
    next_cursor: str | None
