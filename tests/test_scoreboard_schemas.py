import unittest
from uuid import uuid4

from pydantic import ValidationError

from app.schemas.scoreboard import CreateScoreboardRequest, ScoreUpdateRequest


class ScoreboardSchemaTests(unittest.TestCase):
    def test_create_a_two_sided_scoreboard_for_the_booked_sport(self):
        data = {
            "booking_id": uuid4(),
            "sport": " Table Tennis ",
            "home": {"name": "Home", "members": [" Maya "]},
            "away": {"name": "Away", "members": ["Arun"]},
        }
        board = CreateScoreboardRequest(**data)
        self.assertEqual(board.sport, "table tennis")
        self.assertEqual(board.home.members, ["Maya"])
        for change in (
            {"away": None},
            {"home": {"name": "Home", "members": []}},
            {"scorer_id": 2},
        ):
            with self.assertRaises(ValidationError):
                CreateScoreboardRequest.model_validate(data | change)

    def test_each_click_carries_its_event_id_and_expected_version(self):
        click = {"event_id": uuid4(), "expected_version": 0, "side": "home", "delta": 1}
        self.assertEqual(ScoreUpdateRequest(**click).event_id, click["event_id"])
        correction = ScoreUpdateRequest.model_validate(
            click | {"delta": -1, "reason": "Duplicate point"}
        )
        self.assertEqual(correction.delta, -1)
        for change in (
            {"expected_version": -1},
            {"delta": 0},
            {"delta": True},
            {"delta": 2},
            {"delta": -1},
            {"side": "other"},
            {"scorer_id": 4},
        ):
            with self.assertRaises(ValidationError):
                ScoreUpdateRequest.model_validate(click | change)
