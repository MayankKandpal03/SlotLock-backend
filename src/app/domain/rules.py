from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from ..schema.rules import Day, Policy

WEEKDAYS: tuple[Day, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@dataclass(frozen=True)
class Facts:
    local_start: datetime
    now: datetime | None = None
    paid_paise: int | None = None
    court_id: int | None = None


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

    pricing = ruleset.pricing
    schedule = next(
        (c for c in pricing.courts if c.court_id == facts.court_id), pricing
    )
    start = facts.local_start
    day = WEEKDAYS[start.weekday()]
    price = schedule.weekday_paise.get(day, schedule.base_paise)
    clock = start.strftime("%H:%M")
    for window in schedule.periods:
        if day in window.days and window.start <= clock < window.end:
            amount = Decimal(price) * window.multiplier
            return Decision(
                int(amount.to_integral_value(rounding=ROUND_HALF_UP)),
                ("peak",),
                version,
            )
    return Decision(
        price, ("weekday" if day in schedule.weekday_paise else "base",), version
    )
