from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from app.config import Settings
from app.main import app
from app.models import Event, Followup, Lead, Message, Seller, UsageMonthly, WaTemplate
from app.services.alerts import SELLER_EXAMPLES, SELLER_TEMPLATES
from app.services.templates import fill
from app.services.whatsapp import WhatsAppError, platform_account
from app.worker import (
    alert_seller_of_reply,
    process_lead,
    queue_due_followups,
    queue_missed_alerts,
)
from tests.test_intake import address, change, push, rows
from tests.test_whatsapp import (
    ACCOUNT,
    connected,
    ctx,
    receive_lead,
    reply,
    run_jobs,
    wa,
)

SELLER_PHONE = "+919825012345"


async def pass_time(ctx, **ago):
    """Everything that happened so far moves into the past; then the worker does its rounds."""
    delta = timedelta(**ago)
    async with app.state.sessionmaker() as db:
        moves = {
            Followup: ("due_at", "sent_at", "created_at"),
            Message: ("sent_at",),
            Lead: ("created_at", "first_contacted_at", "first_reply_at"),
        }
        for model, names in moves.items():
            values = {name: getattr(model, name) - delta for name in names}
            await db.execute(update(model).values(**values))
        await db.commit()
    await queue_due_followups(ctx)
    await run_jobs(ctx)


async def states():
    return {f.kind: f.status for f in await rows(Followup)}


def names(sent):
    return [name.removeprefix("leadlocker_").removesuffix("_v1") for _, _, name, _ in sent]


# --- Reminders


async def test_three_reminders_are_scheduled(connected, ctx):
    await receive_lead(connected, ctx)
    now = datetime.now(UTC)
    days = {
        f.kind: round((f.due_at - now).total_seconds() / 86400, 2)
        for f in await rows(Followup)
        if f.status == "scheduled"
    }
    assert days == {"chase_d1": 1, "chase_d3": 3, "chase_d7": 7}


async def test_reminders_go_out_on_days_1_3_and_7(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await pass_time(ctx, hours=23)
    assert names(wa.sent) == ["first_reply"]
    await pass_time(ctx, hours=2)
    assert names(wa.sent) == ["first_reply", "followup_1"]
    await pass_time(ctx, days=2)
    assert names(wa.sent) == ["first_reply", "followup_1", "followup_1"]
    await pass_time(ctx, days=4)
    assert names(wa.sent) == ["first_reply", "followup_1", "followup_1", "followup_2"]
    await pass_time(ctx, days=30)
    assert len(wa.sent) == 4
    assert set((await states()).values()) == {"sent"}


async def test_reply_after_a_reminder_stops_the_rest(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await pass_time(ctx, hours=25)
    await reply(connected)
    await pass_time(ctx, days=10)
    assert len(wa.sent) == 2
    assert await states() == {
        "first_reply": "sent",
        "chase_d1": "sent",
        "chase_d3": "cancelled",
        "chase_d7": "cancelled",
    }


async def test_reply_during_the_first_reply_schedules_nothing(connected, wa, ctx):
    wa.during_send = lambda: reply(connected)
    await receive_lead(connected, ctx)
    assert await states() == {"first_reply": "sent"}


async def test_reply_about_another_enquiry_at_that_moment_counts_too(
    connected,
    wa,
    ctx,
):
    await receive_lead(connected, ctx)
    wa.during_send = lambda: reply(connected, context={"id": "wamid.1"})
    await receive_lead(connected, ctx, UNIQUE_QUERY_ID="2")
    assert "scheduled" not in {f.status for f in await rows(Followup)}


async def test_reminders_do_not_pile_up_after_an_outage(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await pass_time(ctx, days=8)
    assert len(wa.sent) == 2
    await pass_time(ctx, hours=13)
    assert len(wa.sent) == 3
    await pass_time(ctx, hours=13)
    assert len(wa.sent) == 4


async def test_reminder_waits_a_day_for_approval_from_when_it_was_due(
    connected,
    wa,
    ctx,
):
    await receive_lead(connected, ctx)
    await change(WaTemplate, status="PENDING")
    await pass_time(ctx, days=3, hours=1)
    assert (await states())["chase_d3"] == "scheduled"
    assert (await states())["chase_d1"] == "cancelled"
    await change(WaTemplate, status="APPROVED")
    await pass_time(ctx, hours=1)
    assert names(wa.sent) == ["first_reply", "followup_1"]


async def test_no_reminders_without_a_first_reply(connected, wa, ctx):
    wa.error = WhatsAppError(131026)
    await receive_lead(connected, ctx)
    assert await states() == {"first_reply": "failed"}


@pytest.mark.parametrize("column", [{"automation_paused": True}, {"status": "won"}])
async def test_seller_decisions_stop_reminders(connected, wa, ctx, column):
    await receive_lead(connected, ctx)
    await change(Lead, **column)
    await pass_time(ctx, days=2)
    assert len(wa.sent) == 1


# --- Alerts to the seller


async def alert_events():
    return [e.payload for e in await rows(Event) if e.type == "seller_notified"]


async def test_hot_reply_alerts_the_seller_once(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await change(Lead, tier="hot")
    await reply(connected)
    assert len(await app.state.redis.queued_jobs()) == 1  # at once, not at the next round
    await run_jobs(ctx)
    [(to, name, values)] = wa.alerts
    assert (to, name) == (SELLER_PHONE, "leadlocker_seller_hot_reply_v1")
    assert values == ["Prabhat", "Caustic Soda Flakes", "Noida", "+919999999999",
                      f"https://app.example.com/leads/{(await rows(Lead))[0].id}"]  # fmt: skip
    await reply(connected, "And 200 kg more", id="wamid.in2")
    await run_jobs(ctx)
    await change(Lead, first_reply_at=func.now() - timedelta(minutes=5))
    await queue_missed_alerts(ctx)
    await run_jobs(ctx)
    assert len(wa.alerts) == 1
    assert await alert_events() == [{"kind": "reply", "tier": "hot", "channel": "whatsapp"}]
    assert "alert" in {u.kind for u in await rows(UsageMonthly)}


async def test_other_replies_use_the_calm_text(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await change(Lead, tier="warm")
    await reply(connected)
    await run_jobs(ctx)
    assert [name for _, name, _ in wa.alerts] == ["leadlocker_seller_reply_v1"]


async def test_stop_does_not_alert(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await reply(connected, "STOP")
    await change(Lead, first_reply_at=func.now() - timedelta(minutes=5))
    await queue_missed_alerts(ctx)
    await run_jobs(ctx)
    assert wa.alerts == []


async def test_email_when_whatsapp_fails(connected, wa, ctx):
    wa.alert_error = WhatsAppError(132001)
    await receive_lead(connected, ctx)
    await change(Lead, tier="hot")
    await reply(connected)
    await run_jobs(ctx)
    [(to, subject, body)] = ctx["email"]
    assert (to, subject) == ("asha@example.com", "HOT lead replied")
    assert "Prabhat" in body and "+919999999999" in body
    assert (await alert_events())[0]["channel"] == "email"


async def test_missed_alert_is_sent_by_the_next_round(connected, wa, ctx):
    wa.alert_error, ctx["email"].works = WhatsAppError(131000, retry=True), False
    await receive_lead(connected, ctx)
    await reply(connected)
    await run_jobs(ctx)  # also clears the claim, as its 60 seconds would
    assert await alert_events() == []
    wa.alert_error = None
    await change(Lead, first_reply_at=func.now() - timedelta(seconds=30))
    await queue_missed_alerts(ctx)
    await run_jobs(ctx)
    assert len(wa.alerts) == 1


async def test_daily_limit_keeps_room_for_hot_leads(connected, wa, ctx):
    async def answer(first, count, tier):
        async with app.state.sessionmaker() as db:
            seller_id = await db.scalar(select(Seller.id))
            for i in range(first, first + count):
                db.add(
                    Lead(
                        seller_id=seller_id,
                        im_lead_id=str(i),
                        buyer_phone=f"+9190000000{i:02}",
                        tier=tier,
                        score=50,
                    )
                )
            await db.commit()
        for i in range(first, first + count):
            await reply(connected, id=f"wamid.many{i}", **{"from": f"9190000000{i:02}"})
        for job in await app.state.redis.queued_jobs():
            await alert_seller_of_reply(ctx, *job.args)
        for key in await app.state.redis.keys("arq:*"):
            await app.state.redis.delete(key)

    await answer(0, 9, "warm")
    assert len(wa.alerts) == 7
    await answer(10, 5, "hot")
    assert len(wa.alerts) == 10
    reasons = [p.get("reason") for p in await alert_events()]
    assert reasons.count("daily_limit") == 4


# --- WhatsApp access expired


async def test_expired_access_keeps_leads_waiting_and_alerts_once(
    connected,
    wa,
    ctx,
):
    wa.error = WhatsAppError(190)
    for i in range(3):
        await connected.post(await address(connected), json=push(UNIQUE_QUERY_ID=str(i)))
    for job in await app.state.redis.queued_jobs():
        await process_lead(ctx, *job.args)
    assert [name for _, name, _ in wa.alerts] == ["leadlocker_seller_whatsapp_expired_v1"]
    assert {f.status for f in await rows(Followup)} == {"scheduled"}

    wa.error = None
    before = len(wa.sent)
    await connected.post("/onboarding/wa/connect", json=ACCOUNT)
    await run_jobs(ctx)
    await queue_due_followups(ctx)
    await run_jobs(ctx)
    assert len(wa.sent) - before == 3


# --- Texts


@pytest.mark.parametrize("name", SELLER_TEMPLATES)
def test_alert_texts_follow_metas_rules(name):
    body = SELLER_TEMPLATES[name]
    assert not body.startswith("{{") and not body.rstrip(".").endswith("}}")
    assert "{{" not in fill(body, SELLER_EXAMPLES[name])


def test_values_are_filled_in_once():
    assert fill("{{1}} and {{2}}", ["{{2}}", "b"]) == "{{2}} and b"


def test_own_number_is_only_used_when_complete():
    meta = {"whatsapp_backend": "meta", "voice_backend": "disabled"}
    meta |= {"platform_wa_phone_id": "1", "platform_wa_waba_id": "2"}
    assert platform_account(Settings(**meta)) is None
    assert platform_account(Settings(**meta, platform_wa_token="t")) == ("1", "2", "t")
    assert platform_account(Settings(whatsapp_backend="disabled")) is None
