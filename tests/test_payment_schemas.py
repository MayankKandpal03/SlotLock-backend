import unittest

from pydantic import ValidationError

from app.schemas.payments import OfferRequest, PlatformOfferRequest


class PaymentSchemaTests(unittest.TestCase):
    def setUp(self):
        self.offer = {
            "code": "COURT10",
            "starts_at": "2026-12-01T00:00:00Z",
            "ends_at": "2027-01-01T00:00:00Z",
        }

    def test_fixed_and_percentage_offers_have_one_funding_scope(self):
        self.assertEqual(OfferRequest(**self.offer, fixed_paise=1000).fixed_paise, 1000)
        offer = PlatformOfferRequest(
            **self.offer, percentage_bps=1000, eligible_venue_ids=[1, 2]
        )
        self.assertEqual(offer.eligible_venue_ids, [1, 2])
        for changes in (
            {"funding": "platform"},
            {"eligible_venue_ids": [1]},
            {"owner_id": 2},
        ):
            with self.assertRaises(ValidationError):
                OfferRequest.model_validate(
                    self.offer | {"fixed_paise": 1000} | changes
                )

    def test_rejects_ambiguous_or_unusable_discounts(self):
        for values in (
            {},
            {"fixed_paise": 0},
            {"fixed_paise": 1.5},
            {"fixed_paise": 100, "percentage_bps": 20},
            {"percentage_bps": 10001},
            {"fixed_paise": 500, "ends_at": self.offer["starts_at"]},
            {"fixed_paise": 10, "redemption_limit": 1, "per_player_limit": 2},
        ):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                OfferRequest.model_validate(self.offer | values)
