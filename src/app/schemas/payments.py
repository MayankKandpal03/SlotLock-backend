from typing import Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from .booking import OfferCode
from .common import Identifier, Paise, PositiveCount, Reason, RequestModel


class OfferRequest(RequestModel):
    code: OfferCode
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    minimum_spend_paise: Paise = 0
    fixed_paise: int | None = Field(default=None, strict=True, gt=0)
    percentage_bps: int | None = Field(default=None, strict=True, ge=1, le=10000)
    redemption_limit: PositiveCount | None = None
    per_player_limit: PositiveCount | None = None

    @model_validator(mode="after")
    def check_terms(self) -> Self:
        if (self.fixed_paise is None) == (self.percentage_bps is None):
            raise ValueError("Specify exactly one discount amount or percentage")
        if self.starts_at >= self.ends_at:
            raise ValueError("Offer must end after it starts")
        if (
            self.redemption_limit
            and self.per_player_limit
            and self.per_player_limit > self.redemption_limit
        ):
            raise ValueError("Player limit cannot exceed the overall limit")
        return self


class PlatformOfferRequest(OfferRequest):
    eligible_venue_ids: list[Identifier] = Field(min_length=1, max_length=1000)


class OfferResponse(OfferRequest):
    id: UUID
    funding: Literal["owner", "platform"]
    eligible_venue_ids: list[Identifier]


class RefundResponse(BaseModel):
    id: UUID
    booking_id: UUID
    amount_paise: Paise
    status: Literal["pending", "processed", "failed"]
    support_reference: str


class AdminRefundRequest(RequestModel):
    # The service caps the authorized refund at the remaining refundable capture.
    amount_paise: int = Field(strict=True, gt=0)
    reason: Reason


class PaymentResponse(BaseModel):
    attempt_id: UUID
    booking_id: UUID
    status: Literal["pending", "captured", "failed", "expired"]
    amount_paise: Paise
    currency: Literal["INR"] = "INR"
    support_reference: str


class ReceiptResponse(BaseModel):
    booking_id: UUID
    receipt_number: str
    captured_at: AwareDatetime
    amount_paise: Paise
    currency: Literal["INR"] = "INR"
    refunds: list[RefundResponse]
