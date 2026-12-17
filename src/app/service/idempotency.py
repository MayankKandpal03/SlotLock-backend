import json
from hashlib import sha256

from sqlalchemy import BigInteger, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.errors import ConflictError, InvalidInputError
from ..model import IdempotencyKey


async def lock_key(
    db: AsyncSession, user_id: int, key: str, operation: str, body: dict
) -> tuple[str, IdempotencyKey | None]:
    """Hold a nonblocking transaction lock through mutation and response storage."""
    digest = sha256(f"{user_id}:{key}".encode()).digest()
    lock_id = int.from_bytes(digest[:8], "big", signed=True)
    locked = await db.scalar(
        select(func.pg_try_advisory_xact_lock(cast(lock_id, BigInteger)))
    )
    if not locked:
        raise ConflictError("Request with this key is in progress")

    canonical = json.dumps([operation, body], sort_keys=True, separators=(",", ":"))
    request_hash = sha256(canonical.encode()).hexdigest()
    existing = await db.get(IdempotencyKey, (user_id, key))
    if existing and existing.request_hash != request_hash:
        raise InvalidInputError("Idempotency-Key already used for a different request")
    return request_hash, existing


async def save_result(
    db: AsyncSession, user_id: int, key: str, request_hash: str, code: int, body: dict
) -> None:
    db.add(
        IdempotencyKey(
            user_id=user_id,
            key=key,
            request_hash=request_hash,
            response_code=code,
            response_body=body,
        )
    )
    await db.commit()
