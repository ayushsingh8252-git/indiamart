import asyncio
import logging
import re
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager

from arq.connections import ArqRedis
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis.asyncio import ConnectionPool
from sqlalchemy import text

from app.config import get_settings
from app.db import make_engine, make_sessionmaker
from app.monitoring import start_monitoring
from app.routes import (
    account,
    admin,
    auth,
    calls,
    invoices,
    leads,
    quotes,
    seller,
    today,
    webhooks,
    whatsapp,
)
from app.services.whatsapp import make_whatsapp

log = logging.getLogger("uvicorn.error")
CHECK_TIMEOUT_SECONDS = 2


class HideWebhookSecret(logging.Filter):
    """Keeps two things out of the log: the secret in the addresses that IndiaMART and Sarvam
    post to, and what a seller searches for, which is often a buyer's name or number."""

    SECRET = re.compile(r"(/webhooks/(?:indiamart|voice/[^/?\s]+)/)[^/?\s]+|([?&]q=)[^&\s]+")

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                self.SECRET.sub(lambda m: f"{m[1] or m[2]}***", a) if isinstance(a, str) else a
                for a in record.args
            )
        return True


logging.getLogger("uvicorn.access").addFilter(HideWebhookSecret())


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    app.state.engine = make_engine(settings.database_url)
    app.state.sessionmaker = make_sessionmaker(app.state.engine)
    app.state.redis = ArqRedis(ConnectionPool.from_url(settings.redis_url))
    app.state.whatsapp = make_whatsapp(settings)
    yield
    await app.state.whatsapp.close()
    await app.state.redis.aclose(close_connection_pool=True)
    await app.state.engine.dispose()


start_monitoring(get_settings())
app = FastAPI(title="LeadLocker API", lifespan=lifespan)
app.include_router(auth.router)
app.include_router(seller.router)
app.include_router(account.router)
app.include_router(admin.router)
app.include_router(today.router)
app.include_router(leads.router)
app.include_router(quotes.router)
app.include_router(invoices.router)
app.include_router(calls.router)
app.include_router(webhooks.router)
app.include_router(whatsapp.router)


@app.exception_handler(RequestValidationError)
async def invalid_input(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Name the bad fields without echoing what was typed, which may be a password."""
    fields = list(dict.fromkeys(str(e["loc"][1]) for e in exc.errors() if len(e["loc"]) > 1))
    return JSONResponse({"detail": "invalid", "fields": fields}, status_code=422)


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
