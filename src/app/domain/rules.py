from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from ..schema.rules import Policy

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@dataclass(frozen=True)
class Facts:
    local_start: datetime
    now: datetime | None = None
    paid_paise: int | None = None


@dataclass(frozen=True)
class Decision:
    outcome: int
    reasons: tuple[str, ...]
    rule_version: int


def decide(facts: Facts, ruleset: Policy, version: int) -> Decision:
    if facts.paid_paise is not None:
        if facts.now is None:
            raise ValueError("Cancellation requires a timestamp")
        remaining = facts.local_start.astimezone(UTC) - facts.now.astimezone(UTC)
        for tier in ruleset.cancellation.refund_tiers:
            if remaining.total_seconds() >= tier.hours_before * 3600:
                amount = Decimal(facts.paid_paise) * tier.refund_pct / 100
                return Decision(
                    int(amount.to_integral_value(rounding=ROUND_HALF_UP)),
                    (f"at_least_{tier.hours_before}h", f"refund_{tier.refund_pct}pct"),
                    version,
                )
        raise ValueError("Booking already started")

    price = ruleset.pricing.base_paise
    peak = ruleset.pricing.peak
    start = facts.local_start
    if (
        peak
        and WEEKDAYS[start.weekday()] in peak.days
        and peak.start <= start.strftime("%H:%M") < peak.end
    ):
        amount = Decimal(price) * peak.multiplier
        return Decision(
            int(amount.to_integral_value(rounding=ROUND_HALF_UP)), ("peak",), version
        )
    return Decision(price, ("base",), version)
