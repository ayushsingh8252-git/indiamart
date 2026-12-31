import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from arq.connections import RedisSettings

from app.config import get_settings
from app.db import make_engine, make_sessionmaker
from app.email import make_email_sender
from app.models import AuthToken, Seller
from app.security import sha256

LINK_LIFETIME = timedelta(minutes=15)


async def ping(ctx: dict) -> str:
    """Proves that a queued job reaches the worker."""
    return "pong"


async def send_magic_link(ctx: dict, seller_id: str) -> None:
    """The link is created here so that it never sits in the queue or in job logs."""
    token = secrets.token_urlsafe(32)
    async with ctx["sessionmaker"]() as db:
        seller = await db.get(Seller, UUID(seller_id))
        if seller is None:
            return
        db.add(
            AuthToken(
                token_hash=sha256(token),
                seller_id=seller.id,
                expires_at=datetime.now(UTC) + LINK_LIFETIME,
            )
        )
        await db.commit()
    link = f"{get_settings().public_base_url.rstrip('/')}/login/verify?token={token}"
    await ctx["email"].send(
        seller.email,
        "Log in to LeadLocker",
        f"Open this link to log in. It works once, for 15 minutes.\n{link}\n\n"
        "If you did not ask for this, ignore this email.",
    )


async def startup(ctx: dict) -> None:
    settings = get_settings()
    ctx["engine"] = make_engine(settings.database_url)
    ctx["sessionmaker"] = make_sessionmaker(ctx["engine"])
    ctx["email"] = make_email_sender(settings)


async def shutdown(ctx: dict) -> None:
    await ctx["engine"].dispose()


class WorkerSettings:
    functions = [ping, send_magic_link]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    health_check_interval = 30
