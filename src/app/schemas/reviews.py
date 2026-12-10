from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from .common import HttpsUrl, Identifier, Reason, RequestModel


class VenuePhotoTarget(RequestModel):
    purpose: Literal["venue_photo"]
    venue_id: Identifier


class ReviewPhotoTarget(RequestModel):
    purpose: Literal["review_photo"]
    booking_id: UUID


class VenueEvidenceTarget(RequestModel):
    purpose: Literal["venue_evidence"]
    venue_id: Identifier


type UploadTarget = Annotated[
    VenuePhotoTarget | ReviewPhotoTarget | VenueEvidenceTarget,
    Field(discriminator="purpose"),
]


class UploadRequest(RequestModel):
    target: UploadTarget
    content_type: Literal["image/jpeg", "image/png", "image/webp"]
    size_bytes: int = Field(strict=True, gt=0, le=5 * 1024 * 1024)


class UploadResponse(BaseModel):
    upload_id: UUID
    upload_url: HttpsUrl = Field(repr=False)
    expires_at: AwareDatetime


class VenuePhotoRequest(RequestModel):
    upload_id: UUID


class ReviewRequest(RequestModel):
    # Creation and full replacement share the same editable fields.
    rating: int = Field(strict=True, ge=1, le=5)
    text: str | None = Field(default=None, max_length=2000, pattern=r"^[^\x00]*$")
    photo_ids: list[UUID] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def require_distinct_photos(self) -> Self:
        if len(set(self.photo_ids)) != len(self.photo_ids):
            raise ValueError("Attach each photo only once")
        return self


class ReviewResponse(BaseModel):
    id: UUID
    reviewer_name: str
    rating: int = Field(ge=1, le=5)
    text: str | None
    photo_urls: list[HttpsUrl]
    created_at: AwareDatetime


class ReportContentRequest(RequestModel):
    reason: Reason


class ModerateContentRequest(RequestModel):
    decision: Literal["approve", "hide"]
    reason: Reason
