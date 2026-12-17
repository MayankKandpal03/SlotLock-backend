import json
from datetime import UTC, datetime
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError

from ..core import settings
from ..core.errors import ConflictError, RateLimitError
from ..core.observability import redis_degraded
from ..model import HoldReceipt
from ..model.booking import slot_bounds

TTL_SECONDS = 300

# Use Redis time across replicas. Expire the bucket only once it would be full.
BUCKET = """
local clock = redis.call('TIME')
local now = tonumber(clock[1]) + tonumber(clock[2]) / 1000000
local cap, interval = tonumber(ARGV[1]), tonumber(ARGV[2])
local old = redis.call('HMGET', KEYS[1], 'tokens', 'ts')
local elapsed = math.max(0, now - (tonumber(old[2]) or now))
local tokens = math.min(cap, (tonumber(old[1]) or cap) + elapsed / interval)
local wait = 0
if tokens >= 1 then
    tokens = tokens - 1
else
    wait = math.ceil((1 - tokens) * interval)
end
redis.call('HSET', KEYS[1], 'tokens', tokens, 'ts', now)
redis.call('EXPIRE', KEYS[1], cap * interval)
return wait
"""

ACQUIRE = """
if not redis.call('SET', KEYS[1], ARGV[1], 'NX', 'PX', ARGV[2]) then return 0 end
redis.call('SET', KEYS[2], ARGV[3], 'PX', ARGV[2])
return 1
"""

RELEASE = """
redis.call('DEL', KEYS[2])
if redis.call('GET', KEYS[1]) == ARGV[1] then
    return redis.call('DEL', KEYS[1])
end
return 0
"""


def slot_key(court_id: int, start: datetime) -> str:
    return f"slotlock:hold:{court_id}:{int(start.timestamp())}"


def lookup_key(hold_id: UUID) -> str:
    return f"slotlock:hold:id:{hold_id}"


async def spend_token(redis: Redis, user_id: int) -> None:
    try:
        wait = await redis.eval(
            BUCKET,
            1,
            f"slotlock:rl:holds:{user_id}",
            settings.HOLD_BUCKET_CAPACITY,
            settings.HOLD_REFILL_SECONDS,
        )
    except (RedisError, OSError) as exc:
        redis_degraded("bucket", exc)
        return
    if wait:
        raise RateLimitError(int(wait))


async def acquire(redis: Redis, hold: HoldReceipt) -> None:
    start, end = slot_bounds(hold.during)
    body = json.dumps(
        {
            "court_id": hold.court_id,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "user_id": hold.user_id,
            "rule_version": hold.rule_version,
            "price_paise": hold.price_paise,
        }
    )
    ttl_ms = int((hold.expires_at - datetime.now(UTC)).total_seconds() * 1000)
    if ttl_ms <= 0:
        raise ConflictError("Slot has already started")
    try:
        acquired = await redis.eval(
            ACQUIRE,
            2,
            slot_key(hold.court_id, start),
            lookup_key(hold.id),
            str(hold.id),
            ttl_ms,
            body,
        )
    except (RedisError, OSError) as exc:
        redis_degraded("acquire", exc)
        return
    if not acquired:
        raise ConflictError("Slot is held")


async def release(redis: Redis, court_id: int, start: datetime, hold_id: UUID) -> None:
    try:
        await redis.eval(
            RELEASE, 2, slot_key(court_id, start), lookup_key(hold_id), str(hold_id)
        )
    except (RedisError, OSError) as exc:
        redis_degraded("release", exc)


async def held_starts(
    redis: Redis, court_id: int, starts: list[datetime]
) -> set[datetime]:
    if not starts:
        return set()
    try:
        values = await redis.mget([slot_key(court_id, start) for start in starts])
    except (RedisError, OSError) as exc:
        redis_degraded("grid", exc)
        return set()
    return {start for start, value in zip(starts, values, strict=True) if value}
