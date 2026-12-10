from typing import Literal

from pydantic import MISSING, AwareDatetime, BaseModel, Field

from .auth import UserResponse
from .common import (
    Credential,
    Email,
    Gender,
    PatchRequest,
    Phone,
    PlayerName,
    RequestModel,
)


class ProfileResponse(UserResponse):
    phone_number: Phone
    gender: Gender | None
    email_verified: bool
    phone_verified: bool


class ProfileUpdateRequest(PatchRequest):
    name: PlayerName | MISSING = MISSING
    gender: Gender | None | MISSING = MISSING


class ChangeEmailRequest(RequestModel):
    email: Email
    current_password: Credential = Field(exclude=True, repr=False)


class ChangePhoneRequest(RequestModel):
    phone_number: Phone
    current_password: Credential = Field(exclude=True, repr=False)


class AccountDeletionRequest(RequestModel):
    current_password: Credential = Field(exclude=True, repr=False)


class AccountDeletionResponse(BaseModel):
    status: Literal["pending", "completed"]
    requested_at: AwareDatetime
    pending_booking_count: int = Field(ge=0)
    pending_refund_count: int = Field(ge=0)
