from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from .common import Count, Identifier, Label, Reason, RequestModel
from .venue import Sport


class SideRequest(RequestModel):
    name: Label
    members: list[Label] = Field(min_length=1, max_length=100)


class CreateScoreboardRequest(RequestModel):
    booking_id: UUID
    sport: Sport
    home: SideRequest
    away: SideRequest


class AssignScorerRequest(RequestModel):
    staff_user_id: Identifier


class ScoreUpdateRequest(RequestModel):
    event_id: UUID
    expected_version: Count
    side: Literal["home", "away"]
    delta: Annotated[int, Field(strict=True, ge=-1, le=1)]
    reason: Reason | None = None

    @model_validator(mode="after")
    def check_score_change(self) -> Self:
        if self.delta == 0:
            raise ValueError("A click must change the score by one")
        if self.delta < 0 and self.reason is None:
            raise ValueError("Give a reason for a score correction")
        return self


class ScoreboardSideResponse(BaseModel):
    name: str
    members: list[str]
    score: Count


class ScoreboardResponse(BaseModel):
    match_id: UUID
    booking_id: UUID
    sport: Sport
    version: Count
    home: ScoreboardSideResponse
    away: ScoreboardSideResponse
    status: Literal["live", "final"]


class FinalizeScoreboardRequest(RequestModel):
    expected_version: Count
