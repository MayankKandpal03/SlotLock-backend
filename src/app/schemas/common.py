from typing import Annotated, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    Field,
    HttpUrl,
    SecretStr,
    StrictInt,
    StringConstraints,
    model_validator,
)


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class PatchRequest(RequestModel):
    @model_validator(mode="after")
    def require_changes(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Supply at least one field to update")
        return self


def trim_text(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


def normalize_email(value: str) -> str:
    email = value.lower()
    if len(email) > 255:
        raise ValueError("Email must contain at most 255 characters")
    return email


def require_https(url: HttpUrl) -> HttpUrl:
    if url.scheme != "https" or url.username is not None or url.password is not None:
        raise ValueError("An HTTPS URL without embedded credentials is required")
    return url


type Identifier = Annotated[StrictInt, Field(gt=0, le=2_147_483_647)]
type Count = Annotated[StrictInt, Field(ge=0)]
type PositiveCount = Annotated[StrictInt, Field(gt=0, le=2_147_483_647)]
type IdempotencyKey = Annotated[
    str, Field(min_length=1, max_length=128, pattern=r"^[!-~]+$")
]
type Paise = Annotated[StrictInt, Field(ge=0)]
type Label = Annotated[
    str,
    StringConstraints(min_length=1, max_length=150, pattern=r"^[^\x00]*$"),
    BeforeValidator(trim_text),
]
type Reason = Annotated[
    str,
    StringConstraints(min_length=1, max_length=1000, pattern=r"^[^\x00]*$"),
    BeforeValidator(trim_text),
]
type PlayerName = Annotated[Label, Field(min_length=3, max_length=50)]
type Gender = Annotated[str, Field(max_length=50, pattern=r"^[^\x00]*$")]
type Email = Annotated[
    EmailStr, BeforeValidator(trim_text), AfterValidator(normalize_email)
]
type Phone = Annotated[
    str, Field(pattern=r"^\+[1-9][0-9]{1,14}$"), BeforeValidator(trim_text)
]
type HttpsUrl = Annotated[HttpUrl, AfterValidator(require_https)]
type Credential = Annotated[SecretStr, Field(min_length=1, max_length=2048)]
type NewPassword = Annotated[SecretStr, Field(min_length=8, max_length=128)]


class PageQuery(RequestModel):
    cursor: str | None = Field(default=None, min_length=1, max_length=512)
    limit: int = Field(default=25, ge=1, le=100)


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None = None


class FieldError(BaseModel):
    field: str
    message: str


class ProblemResponse(BaseModel):
    type: str
    title: str
    status: int = Field(ge=400, le=599)
    detail: str
    request_id: UUID
    errors: list[FieldError] = Field(default_factory=list)
