from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Annotated

from arq.connections import ArqRedis
from fastapi import Cookie, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.models import Seller
from app.security import SESSION_COOKIE, read_session, sha256

SEEN_AGAIN = timedelta(hours=1)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessionmaker() as session:
        yield session


def get_redis(request: Request) -> ArqRedis:
    return request.app.state.redis


Db = Annotated[AsyncSession, Depends(get_session)]
Queue = Annotated[ArqRedis, Depends(get_redis)]
Config = Annotated[Settings, Depends(get_settings)]


async def get_current_seller(
    db: Db, config: Config, token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None
) -> Seller:
    seller_id = read_session(token, config.jwt_secret) if token else None
    seller = await db.get(Seller, seller_id) if seller_id else None
    if seller is None:
        raise HTTPException(401, "not_signed_in")
    now = datetime.now(UTC)
    if seller.last_seen_at is None or seller.last_seen_at < now - SEEN_AGAIN:
        seller.last_seen_at = now
        await db.commit()
    return seller


CurrentSeller = Annotated[Seller, Depends(get_current_seller)]


async def limit_attempts(redis: ArqRedis, key: str, maximum: int, window_seconds: int) -> None:
    async with redis.pipeline(transaction=True) as pipe:
        count, _ = await pipe.incr(key).expire(key, window_seconds, nx=True).execute()
    if count > maximum:
        raise HTTPException(429, "too_many_attempts")


def visitor(request: Request) -> str | None:
    """Passed on by the web app, the only one that can reach this API. Missing for other callers."""
    return request.headers.get("x-client-ip")


async def limit_visitor(
    request: Request, redis: ArqRedis, name: str, maximum: int, window_seconds: int = 15 * 60
) -> None:
    """Generous, because many phones in India share one address."""
    if address := visitor(request):
        await limit_attempts(redis, f"limit:{name}:{sha256(address)[:32]}", maximum, window_seconds)
