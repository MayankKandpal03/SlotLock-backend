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
    end: str = Field(alias="to", pattern=r"^(?:(?:[01]\d|2[0-3]):[0-5]\d|24:00)$")
    multiplier: Decimal = Field(
        gt=0, max_digits=8, decimal_places=4, allow_inf_nan=False
    )

    @model_validator(mode="after")
    def validate_peak(self) -> Self:
        if len(set(self.days)) != len(self.days) or self.start >= self.end:
            raise ValueError("Use distinct weekdays and an increasing peak window")
        return self


Amount = Annotated[int, Field(strict=True, ge=0, le=2147483647)]


class Schedule(Input):
    base_paise: Amount
    weekday_paise: dict[Day, Amount] = Field(default_factory=dict)
    # Accept earlier immutable rulesets using a single peak.
    peak: Peak | None = None
    windows: list[Peak] = Field(default_factory=list)

    @property
    def periods(self) -> list[Peak]:
        return [self.peak, *self.windows] if self.peak else self.windows

    @model_validator(mode="after")
    def validate_price(self) -> Self:
        last: dict[Day, str] = {}
        for window in sorted(self.periods, key=lambda w: w.start):
            for day in window.days:
                if last.get(day, "") > window.start:
                    raise ValueError("Pricing windows overlap")
                last[day] = window.end
                price = self.weekday_paise.get(day, self.base_paise)
                if price * window.multiplier > 2147483647:
                    raise ValueError("Peak price exceeds the supported amount")
        return self


class CourtPricing(Schedule):
    court_id: Id = Field(strict=True)


class Pricing(Schedule):
    courts: list[CourtPricing] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_courts(self) -> Self:
        if len({c.court_id for c in self.courts}) != len(self.courts):
            raise ValueError("Use one pricing schedule per court")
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
