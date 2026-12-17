from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    field_validator,
)

from ..model import UserRole

Password = Annotated[str, Field(min_length=8, repr=False)]


class ForgotPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(max_length=100)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()


class LoginRequest(ForgotPasswordRequest):
    password: Password


class RegisterRequest(LoginRequest):
    username: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=2, max_length=50, pattern=r"^[^\x00]+$"
        ),
    ]
    age: int = Field(ge=13, le=2147483647, strict=True)
    contact: str = Field(max_length=15, pattern=r"^\+?[0-9]{10,15}$")
    role: Literal[UserRole.USER, UserRole.OWNER]


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: Password
    new_password: Password


class ResetPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, max_length=128, repr=False)
    new_password: Password


class MessageResponse(BaseModel):
    message: str


class ErrorResponse(BaseModel):
    type: str
    title: str
    status: int
    request_id: str
    success: Literal[False]
    detail: str
    errors: list[dict[str, str]] | None = None


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    email: EmailStr
    role: UserRole


class RefreshSessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: int
    version: int
    created_at: datetime
    expires_at: datetime
    sliding_expiry: datetime
    rotated_at: datetime | None = None
    last_used_at: datetime | None = None
    ip: str | None = None
    user_agent: str | None = None
    current: bool = False


class AccessTokenResponse(BaseModel):
    access_token: str = Field(min_length=1, repr=False)
    token_type: Literal["bearer"] = "bearer"
    user: UserResponse


class TokenPayload(BaseModel):
    model_config = ConfigDict(strict=True)

    sub: str = Field(pattern=r"^[1-9][0-9]{0,9}$")
    iat: int
    exp: int

    @property
    def user_id(self) -> int:
        return int(self.sub)


class AccessTokenPayload(TokenPayload):
    type: Literal["access"]
    sid: str = Field(min_length=1, max_length=64)


class RefreshTokenPayload(TokenPayload):
    type: Literal["refresh"]
    jti: str = Field(min_length=1, max_length=64)
    ver: int = Field(ge=0)
