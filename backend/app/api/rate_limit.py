from fastapi import HTTPException, Request

from app.core.connections import redis_client


async def enforce_rate_limit(
    request: Request,
    *,
    action: str,
    limit: int,
    window_seconds: int = 60,
) -> None:
    client_host = request.client.host if request.client else "unknown"
    key = f"edgefleet:rate-limit:{action}:{client_host}"
    count = await redis_client.incr(key)
    if count == 1:
        await redis_client.expire(key, window_seconds)
    if count > limit:
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded",
            headers={"Retry-After": str(window_seconds)},
        )
