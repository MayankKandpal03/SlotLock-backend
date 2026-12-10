from datetime import time
from typing import Annotated, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    MISSING,
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    Field,
    HttpUrl,
    StringConstraints,
    model_validator,
)

from .common import (
    HttpsUrl,
    Identifier,
    Label,
    PageQuery,
    Paise,
    PatchRequest,
    Phone,
    RequestModel,
    trim_text,
)


def valid_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError("Unknown IANA timezone") from exc
    return value


def google_maps_location(url: HttpUrl) -> HttpUrl:
    if url.host == "maps.app.goo.gl" and url.path and url.path != "/":
        return url
    if (
        url.host in {"maps.google.com", "maps.google.co.in"}
        and url.path == "/"
        and url.query
    ):
        return url
    maps_hosts = {
        "www.google.com",
        "google.com",
        "maps.google.com",
        "goo.gl",
        "www.google.co.in",
        "google.co.in",
    }
    if url.host in maps_hosts and (
        url.path == "/maps" or (url.path or "").startswith("/maps/")
    ):
        return url
    raise ValueError("Supply a Google Maps location link")


def normalize_sport(value: object) -> object:
    return " ".join(value.lower().split()) if isinstance(value, str) else value


def distinct_sports(values: list[str]) -> list[str]:
    if len(values) != len(set(values)):
        raise ValueError("Each sport must appear once per court")
    return values


def venue_local_time(value: time) -> time:
    if value.tzinfo is not None:
        raise ValueError("Supply a venue-local time without an offset")
    return value


type LocalTime = Annotated[time, AfterValidator(venue_local_time)]
type Timezone = Annotated[
    str, Field(min_length=1, max_length=64), AfterValidator(valid_timezone)
]
type MapsLocation = Annotated[HttpsUrl, AfterValidator(google_maps_location)]
type Address = Annotated[
    str,
    StringConstraints(min_length=1, max_length=255, pattern=r"^[^\x00]*$"),
    BeforeValidator(trim_text),
]
type City = Annotated[Label, Field(max_length=100)]
type Sport = Annotated[
    str,
    StringConstraints(min_length=1, max_length=64, pattern=r"^[^\x00]*$"),
    BeforeValidator(normalize_sport),
]
type Sports = Annotated[
    list[Sport], Field(min_length=1, max_length=64), AfterValidator(distinct_sports)
]
type SlotMinutes = Annotated[int, Field(strict=True, gt=0, le=1440)]
type StoredPrice = Annotated[Paise, Field(le=2_147_483_647)]
type Details = Annotated[str, Field(max_length=4000, pattern=r"^[^\x00]*$")]
type Weekday = Annotated[int, Field(strict=True, ge=0, le=6)]


class VenueCreateRequest(RequestModel):
    name: Label
    address_line: Address
    city: City
    maps_url: MapsLocation | None = None
    phone_number: Phone | None = None
    additional_details: Details | None = None
    timezone: Timezone = "Asia/Kolkata"
    opens_at: LocalTime
    closes_at: LocalTime
    default_slot_duration_minutes: SlotMinutes
    base_price_paise: StoredPrice


class VenueUpdateRequest(PatchRequest):
    name: Label | MISSING = MISSING
    address_line: Address | MISSING = MISSING
    city: City | MISSING = MISSING
    maps_url: MapsLocation | MISSING = MISSING
    phone_number: Phone | MISSING = MISSING
    additional_details: Details | None | MISSING = MISSING
    timezone: Timezone | MISSING = MISSING
    opens_at: LocalTime | MISSING = MISSING
    closes_at: LocalTime | MISSING = MISSING
    default_slot_duration_minutes: SlotMinutes | MISSING = MISSING
    base_price_paise: StoredPrice | MISSING = MISSING


class VenueResponse(BaseModel):
    id: Identifier
    name: str
    address_line: str
    city: str
    maps_url: MapsLocation | None
    phone_number: Phone
    timezone: Timezone
    opens_at: LocalTime
    closes_at: LocalTime
    default_slot_duration_minutes: SlotMinutes
    base_price_paise: Paise
    additional_details: str | None
    photo_urls: list[HttpsUrl]
    sports: list[Sport]
    rating_average: float | None = Field(ge=1, le=5)
    review_count: int = Field(ge=0)


class VenueSearchQuery(PageQuery):
    city: City | None = None
    sport: Sport | None = None


class CourtCreateRequest(RequestModel):
    name: Label
    sports: Sports
    max_players: Identifier
    slot_duration_minutes: SlotMinutes | None = None
    base_price_paise: StoredPrice | None = None


class CourtUpdateRequest(PatchRequest):
    name: Label | MISSING = MISSING
    sports: Sports | MISSING = MISSING
    max_players: Identifier | MISSING = MISSING
    slot_duration_minutes: SlotMinutes | None | MISSING = MISSING
    base_price_paise: StoredPrice | None | MISSING = MISSING


class CourtResponse(BaseModel):
    id: Identifier
    venue_id: Identifier
    name: str
    sports: Sports
    max_players: Identifier
    slot_duration_minutes: SlotMinutes | None
    base_price_paise: Paise | None


class WeekdayHoursRequest(RequestModel):
    weekday: Weekday
    opens_at: LocalTime | None
    closes_at: LocalTime | None

    @model_validator(mode="after")
    def require_pair(self) -> Self:
        if (self.opens_at is None) != (self.closes_at is None):
            raise ValueError("Supply both times or set both to null for a closed day")
        return self


class CourtPriceRuleRequest(RequestModel):
    weekday: Weekday
    start_minute: int = Field(strict=True, ge=0, lt=1440)
    end_minute: int = Field(strict=True, gt=0, le=1440)
    price_paise: StoredPrice

    @model_validator(mode="after")
    def require_ordered_window(self) -> Self:
        if self.start_minute >= self.end_minute:
            raise ValueError("End minute must follow start minute")
        return self


class CourtPriceRuleResponse(CourtPriceRuleRequest):
    id: Identifier
    court_id: Identifier


class ClosureRequest(RequestModel):
    # The venue or court comes from the scoped route.
    starts_at: AwareDatetime
    ends_at: AwareDatetime

    @model_validator(mode="after")
    def require_ordered_interval(self) -> Self:
        if self.starts_at >= self.ends_at:
            raise ValueError("Closure must end after it starts")
        return self


class ClosureResponse(ClosureRequest):
    id: Identifier
