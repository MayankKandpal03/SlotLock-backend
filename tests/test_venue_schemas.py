import unittest

from pydantic import ValidationError

from app.schemas.venue import (
    ClosureRequest,
    CourtCreateRequest,
    CourtPriceRuleRequest,
    CourtUpdateRequest,
    VenueCreateRequest,
    VenueUpdateRequest,
    WeekdayHoursRequest,
)


class VenueSchemaTests(unittest.TestCase):
    def setUp(self):
        self.venue = {
            "name": "  Arena  ",
            "address_line": "  2 Road  ",
            "city": "  Pune ",
            "opens_at": "19:00",
            "closes_at": "02:00",
            "default_slot_duration_minutes": 45,
            "base_price_paise": 0,
        }

    def test_venue_draft_and_contact_defaults(self):
        venue = VenueCreateRequest(**self.venue)
        self.assertEqual(
            (venue.name, venue.address_line, venue.city), ("Arena", "2 Road", "Pune")
        )
        self.assertEqual(venue.timezone, "Asia/Kolkata")
        self.assertIsNone(venue.phone_number)
        self.assertLess(venue.closes_at, venue.opens_at)
        self.assertEqual(venue.base_price_paise, 0)

    def test_create_and_update_validate_the_same_fields(self):
        for fields in (
            {"city": " "},
            {"address_line": "\u00a0"},
            {"timezone": "Asia/Typo"},
            {"maps_url": "https://maps.app.goo.gl.example.org/abc"},
            {"owner_id": 1},
            {"base_price_paise": -1},
            {"opens_at": "09:00+05:30"},
        ):
            with self.subTest(fields=fields):
                with self.assertRaises(ValidationError):
                    VenueCreateRequest.model_validate(self.venue | fields)
                with self.assertRaises(ValidationError):
                    VenueUpdateRequest.model_validate(fields)
        venue = VenueUpdateRequest(
            maps_url="https://maps.app.goo.gl/example", closes_at="19:00"
        )
        self.assertEqual(venue.maps_url.host, "maps.app.goo.gl")

    def test_court_price_inheritance_and_shared_sports(self):
        request = CourtCreateRequest(
            name="Turf", sports=["Football", " table   tennis "], max_players=12
        )
        self.assertEqual(request.sports, ["football", "table tennis"])
        self.assertIsNone(request.base_price_paise)
        for fields in (
            {"name": "Court A"},
            {"base_price_paise": None},
            {"base_price_paise": 0},
        ):
            self.assertEqual(
                CourtUpdateRequest.model_validate(fields).model_dump(), fields
            )
        for fields in (
            {"sports": ["football", " Football "]},
            {"sports": []},
            {"max_players": None},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                CourtUpdateRequest.model_validate(fields)

    def test_hours_support_closed_overnight_and_24_hour_days(self):
        for start, end in ((None, None), ("19:00", "02:00"), ("07:00", "07:00")):
            self.assertEqual(
                WeekdayHoursRequest(weekday=0, opens_at=start, closes_at=end).weekday, 0
            )
        for weekday, end in ((7, "09:00"), (4, None)):
            with self.assertRaises(ValidationError):
                WeekdayHoursRequest(weekday=weekday, opens_at="07:00", closes_at=end)

    def test_closure_and_price_window_endpoints(self):
        start = "2026-12-02T18:00:00+05:30"
        closure = ClosureRequest(starts_at=start, ends_at="2026-12-02T14:00:00Z")
        self.assertLess(closure.starts_at, closure.ends_at)
        for end in (start, "2026-12-02T17:00:00+05:30", "2026-12-02T23:00:00"):
            with self.assertRaises(ValidationError):
                ClosureRequest(starts_at=start, ends_at=end)
        rule = CourtPriceRuleRequest(
            weekday=6, start_minute=0, end_minute=1440, price_paise=0
        )
        for changes in (
            {"start_minute": 1440},
            {"end_minute": 0},
            {"end_minute": 1441},
        ):
            with self.assertRaises(ValidationError):
                CourtPriceRuleRequest.model_validate(rule.model_dump() | changes)
