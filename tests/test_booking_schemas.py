import unittest
from uuid import uuid4

from pydantic import TypeAdapter, ValidationError

from app.schemas.booking import (
    CancelBookingRequest,
    CancellationSettlementResponse,
    CheckoutRequest,
    CheckoutResponse,
    GuestBookingRequest,
    HoldRequest,
    QuoteResponse,
    SlotResponse,
)


class BookingSchemaTests(unittest.TestCase):
    def setUp(self):
        self.slot = {
            "court_id": 4,
            "starts_at": "2026-12-12T18:00:00+05:30",
            "sport": "football",
            "party_size": 6,
        }

    def test_hold_boundary_only_accepts_player_choices(self):
        hold = HoldRequest(**self.slot, offer_code="WEEKEND")
        self.assertEqual(hold.party_size, 6)
        for values in (
            {"party_size": True},
            {"starts_at": "2026-12-12T18:00:00"},
            {"player_id": 7},
            {"price_paise": 1},
            {"ends_at": self.slot["starts_at"]},
            {"offer_code": ["A", "B"]},
        ):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                HoldRequest.model_validate(self.slot | values)

    def test_guest_booking_needs_no_checkout_and_cannot_claim_capture(self):
        guest = self.slot | {
            "guest_name": " Maya ",
            "guest_phone_number": "+919876543210",
        }
        for channel in ("phone", "whatsapp", "walk_in"):
            self.assertEqual(
                GuestBookingRequest(**guest, channel=channel).guest_name, "Maya"
            )
        for extra in (
            {"channel": "app"},
            {"channel": "phone", "paid": True},
            {"channel": "phone", "actor_id": 2},
        ):
            with self.assertRaises(ValidationError):
                GuestBookingRequest.model_validate(guest | extra)

    def test_public_slot_contains_no_guest_details(self):
        slot = SlotResponse(
            starts_at=self.slot["starts_at"],
            ends_at="2026-12-12T19:00:00+05:30",
            status="BOOKED",
            price_paise=0,
            guest_name="private",
        )
        self.assertEqual(
            set(slot.model_dump()), {"starts_at", "ends_at", "status", "price_paise"}
        )

    def test_checkout_and_cancellation_accept_only_server_references(self):
        for schema, field in (
            (CheckoutRequest, "hold_id"),
            (CancelBookingRequest, "preview_id"),
        ):
            key = uuid4()
            self.assertEqual(
                schema.model_validate({field: key}).model_dump(), {field: key}
            )
            with self.assertRaises(ValidationError):
                schema.model_validate({field: key, "refund_paise": 999})

    def test_quote_discloses_terms_and_balances_amounts(self):
        data = {
            "base_price_paise": 100_000,
            "discount_paise": 10_000,
            "total_paise": 90_000,
            "cancellation_terms": {
                "policy_version": "launch",
                "venue_timezone": "Asia/Kolkata",
            },
        }
        quote = QuoteResponse(**data)
        terms = quote.cancellation_terms
        self.assertEqual(
            (terms.advance_notice_hours, terms.no_refund_within_hours), (48, 6)
        )
        self.assertEqual(
            (
                terms.advance_refund_bps,
                terms.short_notice_refund_bps,
                terms.same_local_day_refund_bps,
            ),
            (9000, 8000, 5000),
        )
        self.assertTrue(terms.refund_capped_after_processing_costs)
        for changes in (
            {"total_paise": 89_999},
            {"discount_paise": -1},
            {"currency": "USD"},
        ):
            with self.assertRaises(ValidationError):
                QuoteResponse.model_validate(data | changes)

    def test_cancellation_after_costs_reconciles_to_the_paise(self):
        values = {
            "preview_id": uuid4(),
            "booking_id": uuid4(),
            "expires_at": "2026-12-12T10:00:00Z",
            "policy_version": "launch",
            "captured_paise": 100_000,
            "processing_cost_paise": 2_001,
            "refund_paise": 90_000,
            "owner_share_paise": 4_000,
            "platform_share_paise": 3_999,
        }
        self.assertEqual(CancellationSettlementResponse(**values).refund_paise, 90_000)
        capped = values | {
            "processing_cost_paise": 12_000,
            "refund_paise": 88_000,
            "owner_share_paise": 0,
            "platform_share_paise": 0,
        }
        self.assertEqual(CancellationSettlementResponse(**capped).owner_share_paise, 0)
        for changes in (
            {"refund_paise": 100_000},
            {"platform_share_paise": 4_000},
            {"owner_share_paise": 5_000, "platform_share_paise": 2_999},
        ):
            with self.assertRaises(ValidationError):
                CancellationSettlementResponse.model_validate(values | changes)

    def test_free_checkout_response_requires_zero_total_and_omits_payment_attempt(self):
        adapter = TypeAdapter(CheckoutResponse)
        quote = {
            "base_price_paise": 100,
            "discount_paise": 100,
            "total_paise": 0,
            "cancellation_terms": {
                "policy_version": "launch",
                "venue_timezone": "Asia/Kolkata",
            },
        }
        data = {"kind": "free", "booking_id": uuid4(), "quote": quote}
        response = adapter.validate_python(data)
        self.assertEqual(set(response.model_dump()), {"kind", "booking_id", "quote"})
        with self.assertRaises(ValidationError):
            adapter.validate_python(
                data | {"quote": quote | {"discount_paise": 0, "total_paise": 100}}
            )
        with self.assertRaises(ValidationError):
            adapter.validate_python(
                data
                | {
                    "kind": "paid",
                    "attempt_id": uuid4(),
                    "checkout_url": None,
                    "payment_deadline": "2026-12-12T10:00:00Z",
                }
            )
