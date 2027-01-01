import logging
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from arq import cron
from arq.connections import RedisSettings
from sqlalchemy import delete, func, select, update

from app.config import get_settings
from app.db import make_engine, make_sessionmaker
from app.email import make_email_sender
from app.intake import process_payload
from app.models import AuthToken, Event, Followup, Lead, Seller, WaTemplate, WebhookInbox
from app.monitoring import start_monitoring
from app.security import sha256
from app.services.alerts import (
    Channels,
    alert_call,
    alert_payment,
    alert_reply,
    alert_whatsapp_expired,
    replies_without_alert,
    without_alert,
)
from app.services.call_lock import REASONS, stopped_because
from app.services.calls import (
    Called,
    close_lost_calls,
    make_call,
    read_answers,
    recover_calls,
)
from app.services.guards import IST, VOICE_CALL
from app.services.lead_scoring import score_lead
from app.services.llm import make_llm
from app.services.outbound import deliver
from app.services.owner import no_leads_text, sellers_without_leads, weekly_report
from app.services.payment_replies import read_reply, unread_replies
from app.services.privacy import WARN_BEFORE, deletes_at, erase_closed_accounts, erase_old
from app.services.templates import TEMPLATES, account_for, sync_templates
from app.services.voice import make_voice
from app.services.whatsapp import WhatsAppError, make_whatsapp, platform_account

log = logging.getLogger("arq.worker")
# Each call keeps one of the worker's jobs busy for up to three minutes
CALLS_AT_ONCE = 5
LINK_LIFETIME = timedelta(minutes=15)
RAW_LEAD_LIFETIME = timedelta(days=30)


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


async def tell_owner_of_setup(ctx: dict, seller_id: str) -> None:
    """The seller was promised that LeadLocker connects WhatsApp for them."""
    async with ctx["sessionmaker"]() as db:
        seller = await db.get(Seller, UUID(seller_id))
    if seller is None or seller.wa_token:
        return
    owner = get_settings().owner_email
    text = (
        f"{seller.company_name} wants WhatsApp connected.\n"
        f"WhatsApp number: {seller.wa_number}\nMobile: {seller.phone}\nEmail: {seller.email}\n"
    )
    if not owner or not await ctx["email"].send(owner, "Connect WhatsApp for a seller", text):
        log.error("Seller %s waits for WhatsApp to be connected; no email was sent", seller_id)


async def process_lead(ctx: dict, inbox_id: str) -> None:
    async with ctx["sessionmaker"]() as db:
        lead_id = await process_payload(db, UUID(inbox_id))
    if lead_id:
        await score_and_reply(ctx, str(lead_id))


async def score_and_reply(ctx: dict, lead_id: str) -> None:
    followup_id = await score_lead(ctx["sessionmaker"], ctx["llm"], UUID(lead_id))
    if followup_id:
        await send_followup(ctx, str(followup_id))


async def queue_unscored_leads(ctx: dict) -> None:
    """A lead stays unscored only if the worker stopped halfway."""
    async with ctx["sessionmaker"]() as db:
        unscored = await db.scalars(
            select(Lead.id)
            .where(
                Lead.score.is_(None),
                Lead.created_at < func.now() - timedelta(minutes=1),
                Lead.created_at > func.now() - timedelta(days=2),
            )
            .order_by(Lead.created_at)
            .limit(200)
        )
        ids = unscored.all()
    for lead_id in ids:
        await ctx["redis"].enqueue_job("score_and_reply", str(lead_id))


async def send_followup(ctx: dict, followup_id: str) -> None:
    result = await deliver(ctx["sessionmaker"], ctx["whatsapp"], UUID(followup_id))
    if result.expired_seller:
        await alert_whatsapp_expired(channels(ctx), result.expired_seller)


async def check_whatsapp(ctx: dict, seller_id: str) -> None:
    """Meta says that our access to this seller's WhatsApp may have ended."""
    async with ctx["sessionmaker"]() as db:
        seller = await db.get(Seller, UUID(seller_id))
        account = account_for(seller) if seller else None
    if account is None:
        return
    try:
        await ctx["whatsapp"].connect(account)
        return
    except WhatsAppError as exc:
        if exc.retry or exc.code is None:  # Meta is busy; a failed message will show it later
            log.warning("Could not check WhatsApp of seller %s: %s", seller_id, exc)
            return
    async with ctx["sessionmaker"]() as db:
        seller = await db.get(Seller, UUID(seller_id), with_for_update=True)
        if seller is None or account_for(seller) != account:  # connected again meanwhile
            return
        seller.wa_phone_id = seller.wa_waba_id = seller.wa_token = seller.wa_number = None
        db.add(Event(seller_id=seller.id, type="wa_disconnected"))
        await db.commit()
    await alert_whatsapp_expired(channels(ctx), UUID(seller_id))


def channels(ctx: dict) -> Channels:
    settings = get_settings()
    return Channels(
        ctx["sessionmaker"],
        ctx["redis"],
        ctx["whatsapp"],
        platform_account(settings),
        ctx["email"],
        settings.public_base_url.rstrip("/"),
    )


async def alert_seller_of_reply(ctx: dict, lead_id: str) -> None:
    await alert_reply(channels(ctx), UUID(lead_id))


async def read_payment_reply(ctx: dict, event_id: str) -> None:
    lead_id = await read_reply(ctx["sessionmaker"], ctx["llm"], int(event_id))
    if lead_id:
        await alert_seller_of_payment(ctx, str(lead_id))


async def alert_seller_of_payment(ctx: dict, lead_id: str) -> None:
    await alert_payment(channels(ctx), UUID(lead_id))


async def call_lead(ctx: dict, followup_id: str) -> None:
    called = await make_call(ctx["sessionmaker"], ctx["voice"], UUID(followup_id))
    await after_call(ctx, called)


async def after_call(ctx: dict, called: Called) -> None:
    if called.stopped:
        await tell_owner_calls_stopped(ctx)
    if called.call_id:
        await read_call(ctx, str(called.call_id))


async def recover_lost_calls(ctx: dict) -> None:
    if ctx["voice"]:
        for called in await recover_calls(ctx["sessionmaker"], ctx["voice"]):
            await after_call(ctx, called)


async def tell_owner_calls_stopped(ctx: dict) -> None:
    async with ctx["sessionmaker"]() as db:
        reason = await stopped_because(db)
    if reason is None:
        return
    text = (
        f"{REASONS[reason]}\nNo more AI calls go out for any seller.\n"
        "Once the cause is fixed, run: docker compose exec api python -m app.calls_lock resume\n"
    )
    log.error("AI calls are stopped: %s", reason)
    owner = get_settings().owner_email
    if not owner or not await ctx["email"].send(owner, "AI calls have been stopped", text):
        log.error("The owner was not told that AI calls are stopped; no email was sent")


async def read_call(ctx: dict, call_id: str) -> None:
    lead_id = await read_answers(ctx["sessionmaker"], ctx["llm"], UUID(call_id))
    if lead_id:
        await alert_seller_of_call(ctx, str(lead_id))


async def alert_seller_of_call(ctx: dict, lead_id: str) -> None:
    await alert_call(channels(ctx), UUID(lead_id))


async def queue_missed_alerts(ctx: dict) -> None:
    async with ctx["sessionmaker"]() as db:
        ids = await replies_without_alert(db)
        unread = await unread_replies(db)
        payments = await without_alert(db, "payment_reply")
        calls = await without_alert(db, "call_ended")
    for lead_id in ids:
        await ctx["redis"].enqueue_job("alert_seller_of_reply", str(lead_id))
    for event_id in unread:
        await ctx["redis"].enqueue_job("read_payment_reply", str(event_id))
    for lead_id in payments:
        await ctx["redis"].enqueue_job("alert_seller_of_payment", str(lead_id))
    for lead_id in calls:
        await ctx["redis"].enqueue_job("alert_seller_of_call", str(lead_id))


async def queue_due_followups(ctx: dict) -> None:
    """Every scheduled message is sent from here, including ones that had to wait."""
    async with ctx["sessionmaker"]() as db:
        # A crash mid-send leaves "sending". It may have gone out, so do not send it again
        await db.execute(
            update(Followup)
            .where(
                Followup.status == "sending",
                Followup.sent_at < func.now() - timedelta(minutes=10),
            )
            .values(status="failed", cancelled_reason="interrupted")
        )
        await close_lost_calls(db)
        await db.commit()
        due = await db.scalars(
            select(Followup.id)
            .where(
                Followup.status == "scheduled",
                Followup.due_at <= func.now(),
                Followup.kind != VOICE_CALL,
            )
            .order_by(Followup.due_at)
            .limit(500)
        )
        ids = due.all()
        busy = await db.scalar(
            select(func.count())
            .select_from(Followup)
            .where(Followup.kind == VOICE_CALL, Followup.status == "sending")
        )
        calls = await db.scalars(
            select(Followup.id)
            .where(
                Followup.status == "scheduled",
                Followup.due_at <= func.now(),
                Followup.kind == VOICE_CALL,
            )
            .order_by(Followup.due_at)
            .limit(max(0, CALLS_AT_ONCE - busy))
        )
        call_ids = calls.all()
    for followup_id in ids:
        await ctx["redis"].enqueue_job("send_followup", str(followup_id))
    for followup_id in call_ids:
        await ctx["redis"].enqueue_job("call_lead", str(followup_id))


async def sync_seller_templates(ctx: dict, seller_id: str) -> None:
    await sync_templates(ctx["sessionmaker"], ctx["whatsapp"], UUID(seller_id))


async def sync_waiting_templates(ctx: dict) -> None:
    """Meta tells us its decisions, but this catches any message that got lost."""
    approved = (
        select(func.count())
        .select_from(WaTemplate)
        .where(WaTemplate.seller_id == Seller.id, WaTemplate.status == "APPROVED")
        .scalar_subquery()
    )
    async with ctx["sessionmaker"]() as db:
        waiting = await db.scalars(
            select(Seller.id).where(Seller.wa_phone_id.is_not(None), approved < len(TEMPLATES))
        )
        ids = waiting.all()
    for seller_id in ids:
        await ctx["redis"].enqueue_job("sync_seller_templates", str(seller_id))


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
        emails = await db.scalars(
            select(Seller.email).where(
                Seller.deletion_requested_at.is_(None), earlier.exists(), ~recent.exists()
            )
        )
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


async def tell_owner(ctx: dict, subject: str, text: str) -> None:
    owner = get_settings().owner_email
    if not owner or not await ctx["email"].send(owner, subject, text):
        log.error("The owner did not get the email: %s", subject)


async def tell_owner_of_silence(ctx: dict) -> None:
    async with ctx["sessionmaker"]() as db:
        silent = await sellers_without_leads(db)
    if silent:
        await tell_owner(ctx, "Sellers without leads since yesterday", no_leads_text(silent))


async def send_weekly_report(ctx: dict) -> None:
    async with ctx["sessionmaker"]() as db:
        text = await weekly_report(db, f"{get_settings().public_base_url.rstrip('/')}/admin")
    await tell_owner(ctx, "LeadLocker: your week", text)


async def send_deletion_email(ctx: dict, seller: Seller, subject: str) -> bool:
    day = deletes_at(seller).astimezone(IST)
    return await ctx["email"].send(
        seller.email,
        subject,
        f"Your LeadLocker account and all your leads will be deleted on {day:%d %B %Y}. "
        "No messages or calls go out any more.\n\n"
        "Did you change your mind, or was this not you? Log in before that day and press "
        f'"Keep my account":\n{get_settings().public_base_url.rstrip("/")}/account',
    )


async def tell_seller_of_deletion(ctx: dict, seller_id: str) -> None:
    async with ctx["sessionmaker"]() as db:
        seller = await db.get(Seller, UUID(seller_id))
    if seller and seller.deletion_requested_at:
        await send_deletion_email(ctx, seller, "Your LeadLocker account is being deleted")


async def warn_before_deletion(ctx: dict) -> None:
    """Once, two days before."""
    soon = func.now() - timedelta(days=get_settings().account_deletion_days) + WARN_BEFORE
    warned = select(Event.id).where(
        Event.seller_id == Seller.id,
        Event.type == "deletion_warning_sent",
        Event.created_at > Seller.deletion_requested_at,
    )
    async with ctx["sessionmaker"]() as db:
        sellers = await db.scalars(
            select(Seller).where(Seller.deletion_requested_at <= soon, ~warned.exists())
        )
        for seller in sellers.all():
            try:
                sent = await send_deletion_email(
                    ctx, seller, "In 2 days your LeadLocker account is deleted"
                )
            except Exception:  # keep going for the other sellers
                log.exception("Could not send a deletion email")
                continue
            if sent:
                db.add(Event(seller_id=seller.id, type="deletion_warning_sent"))
                await db.commit()


async def delete_old_details(ctx: dict) -> None:
    """Accounts whose 30 days are over, and leads older than 24 months."""
    try:
        accounts = await erase_closed_accounts(ctx["sessionmaker"])
    finally:  # one job must not hold up the other
        leads = await erase_old(ctx["sessionmaker"])
    if accounts or leads:
        log.info("Deleted accounts: %s, old leads: %s", accounts, leads)


async def startup(ctx: dict) -> None:
    settings = get_settings()
    start_monitoring(settings)
    ctx["engine"] = make_engine(settings.database_url)
    ctx["sessionmaker"] = make_sessionmaker(ctx["engine"])
    ctx["email"] = make_email_sender(settings)
    ctx["whatsapp"] = make_whatsapp(settings)
    ctx["voice"] = make_voice(settings)
    ctx["llm"] = make_llm(settings, ctx["redis"])


async def shutdown(ctx: dict) -> None:
    await ctx["llm"].close()
    if ctx["voice"]:
        await ctx["voice"].close()
    await ctx["whatsapp"].close()
    await ctx["engine"].dispose()


class WorkerSettings:
    functions = [
        ping,
        send_magic_link,
        tell_owner_of_setup,
        process_lead,
        score_and_reply,
        send_followup,
        alert_seller_of_reply,
        read_payment_reply,
        alert_seller_of_payment,
        call_lead,
        read_call,
        tell_owner_calls_stopped,
        check_whatsapp,
        tell_seller_of_deletion,
        alert_seller_of_call,
        sync_seller_templates,
    ]
    cron_jobs = [
        cron(process_missed_leads, second=0),
        cron(queue_unscored_leads, second=15),
        cron(queue_due_followups, second=30),
        cron(queue_missed_alerts, second=45),
        cron(recover_lost_calls, second=50),
        cron(sync_waiting_templates, minute={5, 15, 25, 35, 45, 55}),
        cron(warn_silent_feeds, hour=9, minute=0),
        cron(tell_owner_of_silence, hour=9, minute=5),
        cron(send_weekly_report, weekday="mon", hour=9, minute=10),
        cron(warn_before_deletion, hour=10, minute=0),
        cron(delete_old_raw_leads, hour=3, minute=0),
        cron(delete_old_details, hour=3, minute=10, timeout=1800),
    ]
    timezone = IST
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_jobs = 15  # calls take at most CALLS_AT_ONCE of these
    health_check_interval = 30
