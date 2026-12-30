from datetime import UTC, date, datetime
from typing import Annotated

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
)
from pydantic_core import PydanticCustomError

Id = Annotated[int, Field(gt=0, le=2147483647)]
Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f]+$"
    ),
]
LocalDate = Annotated[date, Field(ge=date(2, 1, 1), le=date(9998, 12, 31))]


def require_iso(value: object) -> str:
    if not isinstance(value, str) or len(value) < 16 or value[10] not in "Tt ":
        raise PydanticCustomError("timestamp", "Use an ISO timestamp with an offset")
    return value


def utc_timestamp(value: datetime) -> datetime:
    if not 2 <= value.year <= 9998:
        raise PydanticCustomError("timestamp", "Timestamp outside supported range")
    return value.astimezone(UTC)


Timestamp = Annotated[
    AwareDatetime, BeforeValidator(require_iso), AfterValidator(utc_timestamp)
]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PageRequest(Input):
    limit: int = Field(default=20, ge=1, le=100)
    cursor: str | None = Field(default=None, min_length=1, max_length=200)


class Cursor(Input):
    created_at: AwareDatetime
    id: Id


class SlotCursor(Input):
    start: AwareDatetime
    id: Id


class Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)
