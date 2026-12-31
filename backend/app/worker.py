import logging
import secrets
from datetime import UTC, datetime, timedelta, timezone
from uuid import UUID

from arq import cron
from arq.connections import RedisSettings
from sqlalchemy import delete, func, select

from app.config import get_settings
from app.db import make_engine, make_sessionmaker
from app.email import make_email_sender
from app.intake import process_payload
from app.models import AuthToken, Lead, Seller, WebhookInbox
from app.security import sha256

log = logging.getLogger("arq.worker")
LINK_LIFETIME = timedelta(minutes=15)
RAW_LEAD_LIFETIME = timedelta(days=30)
IST = timezone(timedelta(hours=5, minutes=30))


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


async def process_lead(ctx: dict, inbox_id: str) -> None:
    async with ctx["sessionmaker"]() as db:
        await process_payload(db, UUID(inbox_id))


async def process_missed_leads(ctx: dict) -> None:
    """Picks up leads that were saved while the queue was down, or whose job was cut short."""
    async with ctx["sessionmaker"]() as db:
        waiting = await db.scalars(
            select(WebhookInbox.id)
            .where(
                WebhookInbox.processed_at.is_(None),
                WebhookInbox.received_at < func.now() - timedelta(seconds=30),
            )
            .order_by(WebhookInbox.received_at)
            .limit(200)
        )
        ids = waiting.all()
    for inbox_id in ids:
        try:
            await process_lead(ctx, str(inbox_id))
        except Exception:  # one bad row must not hold up the rest
            log.exception("Could not process saved lead %s", inbox_id)


async def warn_silent_feeds(ctx: dict) -> None:
    """Email sellers who got leads in the week before, but none in the last 24 hours."""
    day_ago = func.now() - timedelta(days=1)
    recent = select(Lead.id).where(Lead.seller_id == Seller.id, Lead.created_at > day_ago)
    earlier = select(Lead.id).where(
        Lead.seller_id == Seller.id,
        Lead.created_at <= day_ago,
        Lead.created_at > func.now() - timedelta(days=8),
    )
    async with ctx["sessionmaker"]() as db:
        emails = await db.scalars(select(Seller.email).where(earlier.exists(), ~recent.exists()))
        silent = emails.all()
    for email in silent:
        try:
            await ctx["email"].send(
                email,
                "No IndiaMART leads in the last 24 hours",
                "Your IndiaMART feed may be disconnected. In IndiaMART, open Lead Manager, then "
                "Import/Export, then Push API, and check that it is active.\n"
                f"{get_settings().public_base_url.rstrip('/')}/onboarding/im",
            )
        except Exception:  # keep going for the other sellers
            log.exception("Could not send a silent-feed email")


async def delete_old_raw_leads(ctx: dict) -> None:
    """The lead itself is kept in `leads`; the raw copy is only for fixing problems."""
    async with ctx["sessionmaker"]() as db:
        await db.execute(
            delete(WebhookInbox).where(WebhookInbox.processed_at < func.now() - RAW_LEAD_LIFETIME)
        )
        await db.commit()


async def startup(ctx: dict) -> None:
    settings = get_settings()
    ctx["engine"] = make_engine(settings.database_url)
    ctx["sessionmaker"] = make_sessionmaker(ctx["engine"])
    ctx["email"] = make_email_sender(settings)


async def shutdown(ctx: dict) -> None:
    await ctx["engine"].dispose()


class WorkerSettings:
    functions = [ping, send_magic_link, process_lead]
    cron_jobs = [
        cron(process_missed_leads, second=0),
        cron(warn_silent_feeds, hour=9, minute=0),
        cron(delete_old_raw_leads, hour=3, minute=0),
    ]
    timezone = IST
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    health_check_interval = 30
