import unittest
from uuid import uuid4

from pydantic import ValidationError

from app.schemas.reviews import (
    ModerateContentRequest,
    ReviewRequest,
    ReviewResponse,
    UploadRequest,
)


class ReviewSchemaTests(unittest.TestCase):
    def test_uploads_bind_a_single_target_and_limit_type_and_size(self):
        data = {
            "target": {"purpose": "review_photo", "booking_id": uuid4()},
            "content_type": "image/webp",
            "size_bytes": 5 * 1024 * 1024,
        }
        self.assertEqual(UploadRequest(**data).target.purpose, "review_photo")
        for change in (
            {"content_type": "image/svg+xml"},
            {"size_bytes": 0},
            {"size_bytes": data["size_bytes"] + 1},
            {"target": {"purpose": "review_photo", "venue_id": 1}},
            {"object_key": "arbitrary"},
            {"approved": True},
        ):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                UploadRequest.model_validate(data | change)

    def test_review_edit_limits_and_moderation_are_separate(self):
        photos = [uuid4() for _ in range(4)]
        for rating in (1, 5):
            self.assertEqual(
                ReviewRequest(rating=rating, text="a" * 2000, photo_ids=photos).rating,
                rating,
            )
        for change in (
            {"rating": True},
            {"rating": 6},
            {"text": "x" * 2001},
            {"photo_ids": photos + [uuid4()]},
            {"photo_ids": photos[:1] * 2},
            {"approved": True},
            {"player_id": 2},
        ):
            with self.assertRaises(ValidationError):
                ReviewRequest.model_validate({"rating": 4} | change)
        with self.assertRaises(ValidationError):
            ModerateContentRequest(decision="hide", reason=" ")

    def test_public_review_contains_display_identity_only(self):
        review = ReviewResponse(
            id=uuid4(),
            reviewer_name="Maya",
            rating=5,
            text=None,
            photo_urls=[],
            created_at="2026-12-06T12:00:00Z",
            email="private",
            phone_number="private",
        )
        self.assertEqual(
            set(review.model_dump()),
            {"id", "reviewer_name", "rating", "text", "photo_urls", "created_at"},
        )
