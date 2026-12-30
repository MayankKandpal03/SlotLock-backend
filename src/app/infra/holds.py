from redis.asyncio import Redis
from redis.exceptions import RedisError

from ..core import settings
from ..core.errors import RateLimitError
from ..core.observability import redis_degraded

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
