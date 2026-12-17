from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from .common import Id, Input, Output

Day = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
Clock = Annotated[str, Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]


class Peak(Input):
    days: list[Day] = Field(min_length=1, max_length=7)
    start: Clock = Field(alias="from")
    end: Clock = Field(alias="to")
    multiplier: Decimal = Field(
        gt=0, max_digits=8, decimal_places=4, allow_inf_nan=False
    )

    @model_validator(mode="after")
    def validate_peak(self) -> Self:
        if len(set(self.days)) != len(self.days) or self.start >= self.end:
            raise ValueError("Use distinct weekdays and an increasing peak window")
        return self


class Pricing(Input):
    base_paise: int = Field(strict=True, ge=0, le=2147483647)
    peak: Peak | None = None

    @model_validator(mode="after")
    def validate_price(self) -> Self:
        if self.peak and self.base_paise * self.peak.multiplier > 2147483647:
            raise ValueError("Peak price exceeds the supported amount")
        return self


class RefundTier(Input):
    hours_before: int = Field(strict=True, ge=0, le=2147483647)
    refund_pct: int = Field(strict=True, ge=0, le=100)


class Cancellation(Input):
    refund_tiers: list[RefundTier] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_tiers(self) -> Self:
        hours = [tier.hours_before for tier in self.refund_tiers]
        if hours != sorted(set(hours), reverse=True) or hours[-1] != 0:
            raise ValueError("Use descending, distinct tiers ending at zero hours")
        return self


class Policy(Input):
    pricing: Pricing
    cancellation: Cancellation


class Publication(Policy):
    version: Id | None = Field(default=None, strict=True)


class RulesResponse(Output):
    venue_id: int
    version: int
    body: Policy
    published_by: int
    published_at: datetime
