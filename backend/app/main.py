import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from redis.asyncio import Redis
from sqlalchemy import text

from app.config import get_settings
from app.db import make_engine, make_sessionmaker

log = logging.getLogger("uvicorn.error")
CHECK_TIMEOUT_SECONDS = 2


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    app.state.engine = make_engine(settings.database_url)
    app.state.sessionmaker = make_sessionmaker(app.state.engine)
    app.state.redis = Redis.from_url(settings.redis_url)
    yield
    await app.state.redis.aclose()
    await app.state.engine.dispose()


app = FastAPI(title="LeadLocker API", lifespan=lifespan)


async def _is_up(name: str, check: Awaitable[object]) -> bool:
    try:
        await asyncio.wait_for(check, CHECK_TIMEOUT_SECONDS)
        return True
    except Exception as exc:  # any failure at all means the dependency is down
        log.warning("Health check failed for %s: %s", name, type(exc).__name__)
        return False


async def _query_database(request: Request) -> None:
    async with request.app.state.sessionmaker() as session:
        await session.execute(text("select 1"))


@app.get("/health")
async def health(request: Request, response: Response) -> dict[str, str]:
    database, redis = await asyncio.gather(
        _is_up("database", _query_database(request)),
        _is_up("redis", request.app.state.redis.ping()),
    )
    if not (database and redis):
        response.status_code = 503
    return {
        "status": "ok" if database and redis else "error",
        "database": "ok" if database else "error",
        "redis": "ok" if redis else "error",
    }
