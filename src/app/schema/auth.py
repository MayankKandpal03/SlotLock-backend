from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(max_length=100)
    password: str = Field(min_length=8, repr=False)


class RegisterRequest(LoginRequest):
    username: str = Field(min_length=2, max_length=50)
    age: int = Field(ge=13)
    contact: str = Field(
        max_length=15,
        pattern=r"^\+?[0-9]{10,15}$",
        description="At least 10 digits, up to 15 characters including an optional +",
    )


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    email: EmailStr
    role: Literal["owner", "staff", "user"]


class TokenResponse(BaseModel):
    access_token: str = Field(min_length=1)
    token_type: Literal["bearer"] = "bearer"
    user: UserResponse


class AccessTokenPayload(BaseModel):
    sub: str = Field(min_length=1)
    type: Literal["access"]
    iat: int
    exp: int


class RefreshTokenPayload(BaseModel):
    sub: str = Field(min_length=1)
    type: Literal["refresh"]
    iat: int
    exp: int
    jti: str = Field(min_length=1)
    ver: str = Field(min_length=1)
