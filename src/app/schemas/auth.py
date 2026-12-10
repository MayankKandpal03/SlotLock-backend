from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    ValidationInfo,
    field_validator,
)

from .common import (
    Credential,
    Email,
    Gender,
    NewPassword,
    Phone,
    PlayerName,
    RequestModel,
)


class PasswordConfirmation(RequestModel):
    password: NewPassword = Field(exclude=True, repr=False)
    confirm_password: NewPassword = Field(exclude=True, repr=False)

    @field_validator("confirm_password")
    @classmethod
    def check_password_confirmation(
        cls, value: SecretStr, info: ValidationInfo
    ) -> SecretStr:
        password = info.data.get("password")
        if password is not None and value != password:
            raise ValueError("Passwords must match")
        return value


class RegisterRequest(PasswordConfirmation):
    name: PlayerName
    age: int = Field(strict=True, ge=1, le=120)
    email: Email
    phone_number: Phone
    gender: Gender | None = None


class LoginRequest(RequestModel):
    email: Email
    password: Credential = Field(exclude=True, repr=False)


class TokenResponse(BaseModel):
    access_token: str = Field(min_length=1, repr=False)
    token_type: Literal["bearer"] = "bearer"


class ForgotPasswordRequest(RequestModel):
    email: Email


class VerifyContactRequest(RequestModel):
    token: Credential = Field(exclude=True, repr=False)


class ResetPasswordRequest(PasswordConfirmation):
    token: Credential = Field(exclude=True, repr=False)


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    age: int
    email: EmailStr
