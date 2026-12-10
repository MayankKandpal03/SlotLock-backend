import unittest
from uuid import uuid4

from pydantic import ValidationError

from app.schemas.operations import (
    AccountStatusRequest,
    ProviderOnboardingResponse,
    PublishVenueRequest,
    StaffInviteRequest,
    VenueApprovalResponse,
    VenueReportQuery,
    VenueReviewRequest,
)


class OperationsSchemaTests(unittest.TestCase):
    def test_basic_publication_submission_and_exceptional_proof(self):
        photos = [uuid4(), uuid4()]
        data = {
            "public_phone_number": "+919876543210",
            "maps_url": "https://www.google.com/maps/place/Pune",
            "photo_ids": photos,
        }
        self.assertEqual(PublishVenueRequest(**data).photo_ids, photos)
        for change in ({"photo_ids": [photos[0]] * 2}, {"payout_status": "verified"}):
            with self.assertRaises(ValidationError):
                PublishVenueRequest.model_validate(data | change)
        self.assertEqual(VenueReviewRequest(decision="publish").decision, "publish")
        with self.assertRaises(ValidationError):
            VenueReviewRequest(decision="request_evidence")

    def test_paid_bookings_need_both_approvals(self):
        for publication, payout, allowed in (
            ("published", "verified", True),
            ("draft", "verified", False),
            ("published", "pending", False),
        ):
            data = {
                "venue_id": 1,
                "publication_status": publication,
                "payout_status": payout,
                "review_message": None,
            }
            self.assertEqual(
                VenueApprovalResponse(
                    **data, paid_bookings_enabled=allowed
                ).payout_status,
                payout,
            )
            if not allowed:
                with self.assertRaises(ValidationError):
                    VenueApprovalResponse(**data, paid_bookings_enabled=True)

    def test_invite_and_status_commands_exclude_actor_and_privilege_fields(self):
        self.assertEqual(
            StaffInviteRequest(email=" STAFF@example.org ").email, "staff@example.org"
        )
        with self.assertRaises(ValidationError):
            StaffInviteRequest(email="staff@example.org", role="owner")
        for data in (
            {"status": "inactive", "reason": "requested"},
            {"status": "suspended", "reason": " "},
            {"status": "active", "reason": "appeal", "actor_id": 2},
        ):
            with self.assertRaises(ValidationError):
                AccountStatusRequest.model_validate(data)

    def test_filter_dates_and_provider_link(self):
        report = VenueReportQuery(start_date="2026-12-01", end_date="2026-12-01")
        self.assertEqual(report.start_date, report.end_date)
        with self.assertRaises(ValidationError):
            VenueReportQuery(start_date="2026-12-02", end_date="2026-12-01")
        with self.assertRaises(ValidationError):
            ProviderOnboardingResponse(
                onboarding_url="http://example.org", expires_at="2026-12-06T12:00:00Z"
            )
