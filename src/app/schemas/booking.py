from datetime import date
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from .common import (
    HttpsUrl,
    Identifier,
    Label,
    PageQuery,
    Paise,
    Phone,
    PositiveCount,
    RequestModel,
)
from .venue import Sport, Timezone

type BookingStatus = Literal[
    "PENDING_PAYMENT", "CONFIRMED", "CANCELLED", "EXPIRED", "COMPLETED"
]
type GuestChannel = Literal["walk_in", "whatsapp", "phone"]
type OfferCode = Annotated[
    str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
]


class AvailabilityQuery(RequestModel):
    day: date
    sport: Sport | None = None


class SlotResponse(BaseModel):
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    status: Literal["FREE", "HELD", "BOOKED"]
    price_paise: Paise


class AvailabilityResponse(BaseModel):
    court_id: Identifier
    day: date
    timezone: Timezone
    slots: list[SlotResponse]


class HoldRequest(RequestModel):
    court_id: Identifier
    starts_at: AwareDatetime
    sport: Sport
    party_size: PositiveCount
    offer_code: OfferCode | None = None


class CancellationTermsResponse(BaseModel):
    policy_version: str = Field(min_length=1)
    venue_timezone: Timezone
    advance_notice_hours: Literal[48] = 48
    advance_refund_bps: Literal[9000] = 9000
    short_notice_refund_bps: Literal[8000] = 8000
    same_local_day_refund_bps: Literal[5000] = 5000
    no_refund_within_hours: Literal[6] = 6
    refund_capped_after_processing_costs: Literal[True] = True


class QuoteResponse(BaseModel):
    base_price_paise: Paise
    discount_paise: Paise
    total_paise: Paise
    currency: Literal["INR"] = "INR"
    offer_code: OfferCode | None = None
    cancellation_terms: CancellationTermsResponse

    @model_validator(mode="after")
    def reconcile_price(self) -> Self:
        if self.base_price_paise - self.discount_paise != self.total_paise:
            raise ValueError("Quote total must equal base price less discount")
        return self


class HoldResponse(BaseModel):
    hold_id: UUID
    court_id: Identifier
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    expires_at: AwareDatetime
    quote: QuoteResponse


class CheckoutRequest(RequestModel):
    hold_id: UUID


class PaidCheckoutResponse(BaseModel):
    kind: Literal["paid"]
    booking_id: UUID
    attempt_id: UUID
    quote: QuoteResponse
    checkout_url: HttpsUrl | None
    payment_deadline: AwareDatetime

    @model_validator(mode="after")
    def require_payable_amount(self) -> Self:
        if self.quote.total_paise == 0:
            raise ValueError("Paid checkout requires a positive total")
        return self


class FreeCheckoutResponse(BaseModel):
    kind: Literal["free"]
    booking_id: UUID
    quote: QuoteResponse

    @model_validator(mode="after")
    def require_zero_total(self) -> Self:
        if self.quote.total_paise != 0:
            raise ValueError("Free checkout requires a zero total")
        return self


type CheckoutResponse = Annotated[
    PaidCheckoutResponse | FreeCheckoutResponse, Field(discriminator="kind")
]


class GuestBookingRequest(RequestModel):
    court_id: Identifier
    starts_at: AwareDatetime
    sport: Sport
    party_size: PositiveCount
    channel: GuestChannel
    guest_name: Label
    guest_phone_number: Phone


class BookingResponse(BaseModel):
    id: UUID
    court_id: Identifier
    sport: Sport
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    party_size: PositiveCount
    channel: Literal["app", "walk_in", "whatsapp", "phone"]
    status: BookingStatus


class BookingHistoryQuery(PageQuery):
    status: BookingStatus | None = None


class CalendarBookingResponse(BookingResponse):
    guest_name: str | None
    guest_phone_number: Phone | None


class CancellationPreviewResponse(BaseModel):
    preview_id: UUID
    booking_id: UUID
    expires_at: AwareDatetime
    policy_version: str
    captured_paise: Paise
    processing_cost_paise: Paise
    refund_paise: Paise
    currency: Literal["INR"] = "INR"

    @model_validator(mode="after")
    def check_available_funds(self) -> Self:
        if self.refund_paise + self.processing_cost_paise > self.captured_paise:
            raise ValueError("Refund and costs exceed the captured amount")
        return self


class CancelBookingRequest(RequestModel):
    preview_id: UUID


class CancellationSettlementResponse(CancellationPreviewResponse):
    owner_share_paise: Paise
    platform_share_paise: Paise

    @model_validator(mode="after")
    def reconcile_split(self) -> Self:
        remaining = self.captured_paise - self.processing_cost_paise - self.refund_paise
        if self.owner_share_paise + self.platform_share_paise != remaining:
            raise ValueError("Cancellation shares must distribute the remaining amount")
        if abs(self.owner_share_paise - self.platform_share_paise) > 1:
            raise ValueError("Cancellation shares must be equal within one paise")
        return self
