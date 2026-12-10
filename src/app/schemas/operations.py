from datetime import date
from typing import Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from .booking import CalendarBookingResponse
from .common import (
    Count,
    Credential,
    Email,
    HttpsUrl,
    Identifier,
    Label,
    Page,
    PageQuery,
    Paise,
    Phone,
    Reason,
    RequestModel,
)
from .venue import MapsLocation


class OwnerProfileRequest(RequestModel):
    business_name: Label | None = None


class OwnerProfileResponse(BaseModel):
    business_name: str | None
    email_verified: bool
    phone_verified: bool


class PublishVenueRequest(RequestModel):
    # The owner confirms the exact contact and location shown in the publishing preview.
    public_phone_number: Phone
    maps_url: MapsLocation
    photo_ids: list[UUID] = Field(min_length=2, max_length=12)

    @model_validator(mode="after")
    def require_distinct_photos(self) -> Self:
        if len(set(self.photo_ids)) != len(self.photo_ids):
            raise ValueError("Each venue photo must be distinct")
        return self


class VenueApprovalResponse(BaseModel):
    venue_id: Identifier
    publication_status: Literal[
        "draft", "submitted", "needs_evidence", "published", "rejected"
    ]
    payout_status: Literal["unverified", "pending", "verified", "restricted"]
    paid_bookings_enabled: bool
    review_message: str | None

    @model_validator(mode="after")
    def check_paid_eligibility(self) -> Self:
        if self.paid_bookings_enabled and (
            self.publication_status != "published" or self.payout_status != "verified"
        ):
            raise ValueError(
                "Paid bookings require both publishing and payout approval"
            )
        return self


class VenueReviewRequest(RequestModel):
    decision: Literal["publish", "request_evidence", "reject"]
    reason: Reason | None = None

    @model_validator(mode="after")
    def explain_follow_up(self) -> Self:
        if self.decision != "publish" and self.reason is None:
            raise ValueError("Give the owner a reason for the requested action")
        return self


class VenueEvidenceRequest(RequestModel):
    evidence_id: UUID


class ProviderOnboardingResponse(BaseModel):
    onboarding_url: HttpsUrl = Field(repr=False)
    expires_at: AwareDatetime


class PayoutEligibilityReviewRequest(RequestModel):
    decision: Literal["approve", "restrict"]
    reason: Reason


class StaffInviteRequest(RequestModel):
    email: Email


class AcceptStaffInviteRequest(RequestModel):
    token: Credential = Field(exclude=True, repr=False)


class StaffMembershipResponse(BaseModel):
    venue_id: Identifier
    user_id: Identifier
    name: str


class VenueReportQuery(PageQuery):
    start_date: date
    end_date: date

    @model_validator(mode="after")
    def require_date_order(self) -> Self:
        if self.end_date < self.start_date:
            raise ValueError("End date must be on or after start date")
        return self


class VenueCalendarResponse(Page[CalendarBookingResponse]):
    venue_id: Identifier


class OwnerDashboardResponse(BaseModel):
    venue_id: Identifier
    start_date: date
    end_date: date
    occupancy_bps: int = Field(ge=0, le=10000)
    confirmed_count: Count
    cancelled_count: Count
    gross_sales_paise: Paise
    discounts_paise: Paise
    refunds_paise: Paise
    commission_paise: Paise
    processing_cost_paise: Paise
    transferred_paise: Paise
    net_payable_paise: int


class TransferResponse(BaseModel):
    id: UUID
    venue_id: Identifier
    amount_paise: Paise
    status: Literal["pending", "transferred", "settled", "failed", "reversed"]


class AccountStatusRequest(RequestModel):
    status: Literal["active", "suspended"]
    reason: Reason


class AccountStatusEventResponse(BaseModel):
    user_id: Identifier
    actor_id: Identifier
    status: Literal["active", "suspended"]
    reason: str
    created_at: AwareDatetime
    request_id: UUID


class PaymentExceptionResponse(BaseModel):
    id: UUID
    support_reference: str
    attempt_id: UUID
    reason: str
    status: Literal["open", "resolved"]


class ResolvePaymentExceptionRequest(RequestModel):
    reason: Reason
