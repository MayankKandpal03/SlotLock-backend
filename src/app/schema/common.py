from datetime import date
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

Id = Annotated[int, Field(gt=0, le=2147483647)]
Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f]+$"
    ),
]
LocalDate = Annotated[date, Field(ge=date(2, 1, 1), le=date(9998, 12, 31))]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PageRequest(Input):
    limit: int = Field(default=20, ge=1, le=100)
    cursor: str | None = Field(default=None, min_length=1, max_length=200)


class Cursor(Input):
    created_at: AwareDatetime
    id: Id


class Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)
