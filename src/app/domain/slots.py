from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

type Slot = tuple[datetime, datetime]


def _boundary(local: datetime, zone: ZoneInfo, *, closing: bool) -> datetime:
    # A repeated clock time can have two instants. For a skipped clock time,
    # advance to the first real local minute after the gap.
    for _ in range(1441):
        candidates = []
        for fold in (0, 1):
            instant = local.replace(tzinfo=zone, fold=fold).astimezone(UTC)
            if instant.astimezone(zone).replace(tzinfo=None) == local:
                candidates.append(instant)
        if candidates:
            return max(candidates) if closing else min(candidates)
        local += timedelta(minutes=1)
    raise ValueError("Time zone skipped more than one local day")


def day_slots(
    day: date, zone: ZoneInfo, opens_at: time, closes_at: time, slot_minutes: int
) -> list[Slot]:
    start = _boundary(datetime.combine(day, opens_at), zone, closing=False)
    close = _boundary(datetime.combine(day, closes_at), zone, closing=True)
    duration = timedelta(minutes=slot_minutes)
    result = []
    while start + duration <= close:
        result.append((start, start + duration))
        start += duration
    return result
