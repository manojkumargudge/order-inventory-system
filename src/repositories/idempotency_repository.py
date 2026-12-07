import hashlib
import json

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.idempotency_key import IdempotencyKey


class IdempotencyConflict(ValueError):
    pass


async def reserve_key(
    db: AsyncSession, user_id: int, operation: str, key: str, payload: object
) -> IdempotencyKey:
    """Reserve the key in the transaction that creates the resource."""
    request_hash = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    await db.execute(
        insert(IdempotencyKey)
        .values(user_id=user_id, operation=operation, key=key, request_hash=request_hash)
        .on_conflict_do_nothing(index_elements=["user_id", "operation", "key"])
    )
    record = await db.get(IdempotencyKey, (user_id, operation, key))
    if record is None:
        raise RuntimeError("Idempotency reservation could not be read.")
    if record.request_hash != request_hash:
        raise IdempotencyConflict("Idempotency key already used with a different request.")
    return record
