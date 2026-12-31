"""The thirteen checks that Stage 2 (AI calls) must pass, by the names it gives."""

import json
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func

from app.config import get_settings
from app.main import app
from app.models import (
    Call,
    DndSuppression,
    Event,
    Followup,
    Lead,
    Seller,
    SellerSettings,
    UsageMonthly,
)
from app.services import guards
from app.services.calls import report_token
from app.services.voice import NO_PRICE, SCRIPT, CallResult, Dialing, MockVoice, script_lines
from tests.test_calls import (  # noqa: F401  fixtures
    GOOD,
    FakeVoice,
    due_now,
    outcome,
    run_jobs,
    silent,
    talk,
    the_call,
    voice_cost,
)
from tests.test_dashboard import only_lead
from tests.test_intake import change, rows
from tests.test_whatsapp import (  # noqa: F401  fixtures
    BUYER,
    connected,
    ctx,
    receive_lead,
    reply,
    wa,
)


async def block(phone):
    async with app.state.sessionmaker() as db:
        db.add(DndSuppression(phone=phone, reason="dnd_registry"))
        await db.commit()


async def skipped():
    return [e.payload["reason"] for e in await rows(Event) if e.type == "call_skipped"]


async def test_voice_trigger_conditions(silent, ctx):  # noqa: F811
    call = await the_call()
    first = next(f for f in await rows(Followup) if f.kind == "first_reply")
    assert call.status == "scheduled"
    assert timedelta(hours=3.9) < call.due_at - first.sent_at <= timedelta(hours=4.1)
    await due_now(ctx, "voice_call")
    assert len(ctx["voice"].calls) == 1


@pytest.mark.parametrize(
    ("setup", "reason"),
    [
        (lambda: change(Seller, voice_budget_rupees=0), "voice_budget_hit"),
        (lambda: block(BUYER), "on_dnd_list"),
        (lambda: change(SellerSettings, voice_enabled=False), "voice_off"),
        (lambda: change(Lead, tier="cold"), "lead_cold"),
        (lambda: change(Lead, first_reply_at=func.now()), "buyer_replied"),
    ],
)
async def test_voice_trigger_conditions_flipped(silent, ctx, setup, reason):  # noqa: F811
    await setup()
    await due_now(ctx, "voice_call")
    assert ctx["voice"].calls == [] and await rows(Call) == []
    assert await skipped() == [reason]


@pytest.mark.parametrize("result", ["no_answer", "failed", "busy"])
async def test_one_attempt_only(silent, ctx, result):  # noqa: F811
    ctx["voice"].result = CallResult(result)
    await due_now(ctx, "voice_call")
    await due_now(ctx, "chase_d1", "voice_call")
    await due_now(ctx, "chase_d3", "voice_call")
    assert len(ctx["voice"].calls) == len(await rows(Call)) == 1
    assert len([f for f in await rows(Followup) if f.kind == "voice_call"]) == 1


async def test_no_call_if_buyer_replied(connected, wa, ctx):  # noqa: F811
    ctx["voice"] = FakeVoice()
    await change(SellerSettings, voice_enabled=True)
    wa.during_send = lambda: reply(connected, "ok")  # faster than the call can be planned
    await receive_lead(connected, ctx)
    assert await the_call() is None


async def test_reply_cancels_the_planned_call(silent, ctx):  # noqa: F811
    await reply(silent, "ok")
    assert await outcome() == ("cancelled", "buyer_replied")
    await due_now(ctx, "voice_call")
    assert ctx["voice"].calls == []


# --- What a provider reports


@pytest.fixture
async def waiting(silent, ctx):  # noqa: F811
    """A call whose result has not come yet, and a way to report it."""
    ctx["voice"].result = Dialing()
    await due_now(ctx, "voice_call")
    [call] = await rows(Call)
    assert call.status == "dialing"

    async def report(token=None, **changes):
        token = token or report_token(get_settings().jwt_secret, call.id)
        words = [
            {"role": "agent" if who == "ai" else "user", "en_text": text}
            for who, text in talk(*GOOD)
        ]
        body = {"status": "connected", "duration": 74, "interaction_transcript": words} | changes
        # json.dumps, because httpx refuses the odd characters that one test sends
        return await silent.post(f"/webhooks/voice/{call.id}/{token}", content=json.dumps(body))

    return report


async def test_2_minute_hard_cap(waiting):
    assert (await waiting(duration=180)).status_code == 200
    [call] = await rows(Call)
    assert (call.status, call.seconds, call.cost_rupees) == ("capped", 180, Decimal("10.5"))
    assert await voice_cost() == Decimal("10.5")  # what it really cost
    # No provider may run over: that stops every AI call
    [stopped] = [e for e in await rows(Event) if e.type == "calls_stopped"]
    assert stopped.payload == {"reason": "too_long", "call_id": str(call.id)}


async def test_dnd_check(silent, ctx):  # noqa: F811
    await block(BUYER)
    await due_now(ctx, "voice_call")
    assert ctx["voice"].calls == [] and await skipped() == ["on_dnd_list"]


async def test_outside_hours(silent, ctx, noon):  # noqa: F811
    """The call waits for the next morning, so it is moved and not dropped."""
    noon["hour"] = 21
    await due_now(ctx, "voice_call")
    call = await the_call()
    assert ctx["voice"].calls == [] and await rows(Call) == []
    assert call.status == "scheduled"
    async with app.state.sessionmaker() as db:
        left = call.due_at - await db.scalar(func.now())
    assert timedelta(hours=12.9) < left <= timedelta(hours=13)


async def test_budget_cap_enforcement(silent, ctx):  # noqa: F811
    lead = await only_lead()
    async with app.state.sessionmaker() as db:
        month = guards.this_month()
        await guards.add_usage(db, lead.seller_id, "voice", month, 0, Decimal(287))
        await db.commit()
    ctx["voice"].result = CallResult("answered", 120, talk(*GOOD))
    await due_now(ctx, "voice_call")
    assert await voice_cost() == 294  # ₹7 more; another call could pass ₹300

    await receive_lead(silent, ctx, UNIQUE_QUERY_ID="second", SENDER_MOBILE="+91-9825011111")
    await due_now(ctx, "voice_call")
    assert await skipped() == ["voice_budget_hit"] and await voice_cost() == 294
    assert [e.payload for e in await rows(Event) if e.type == "budget_hit"] == [{"kind": "voice"}]


async def test_webhook_idempotency(waiting, wa, ctx):  # noqa: F811
    assert (await waiting()).status_code == 200
    [before] = await rows(Call)
    assert (await waiting(duration=100, interaction_transcript=[])).status_code == 200
    [after] = await rows(Call)
    assert (after.status, after.seconds, after.turns) == ("completed", 74, before.turns)
    await run_jobs(ctx)
    assert [e.type for e in await rows(Event)].count("call_ended") == 1
    assert len(wa.alerts) == 1
    [voice] = [u for u in await rows(UsageMonthly) if u.kind == "voice"]
    assert voice.units == 74


async def test_webhook_signature_rejected(waiting):
    other = report_token(get_settings().jwt_secret, (await only_lead()).id)
    for token in ("none", "é", other):
        assert (await waiting(token)).status_code == 401
    assert [c.status for c in await rows(Call)] == ["dialing"]


@pytest.mark.parametrize(
    "bad",
    [{"status": "?"}, {"status": []}, {"duration": "x"}, {"interaction_transcript": [1]}],
)
async def test_unreadable_reports_change_nothing(waiting, bad):
    assert (await waiting(**bad)).status_code == 422
    assert [c.status for c in await rows(Call)] == ["dialing"]


async def test_odd_characters_can_be_saved(waiting):
    words = [{"role": "user", "en_text": "a\x00b\ud800"}]
    assert (await waiting(interaction_transcript=words)).status_code == 200
    assert [c.turns for c in await rows(Call)] == [[["buyer", "ab?"]]]


# --- What was said


async def test_transcript_extraction_qualified(silent, wa, ctx):  # noqa: F811
    await due_now(ctx, "voice_call")
    [call] = await rows(Call)
    assert call.outcome == "qualified"
    assert call.answers == {
        "quantity": "500 kg", "city": "Surat", "needed_by": "this_week",
        "budget": "Around 25,000 rupees", "order_type": "regular",
    }  # fmt: skip
    assert (await only_lead()).status == "qualified"
    [(_, name, values)] = wa.alerts
    assert name == "leadlocker_seller_call_answered_v1" and "500 kg, Surat" in values[2]


async def test_transcript_extraction_not_qualified(silent, wa, ctx):  # noqa: F811
    ctx["voice"].result = CallResult("answered", 15, talk("Yes", "Sorry, not interested"))
    before = (await only_lead()).status
    await due_now(ctx, "voice_call")
    [call] = await rows(Call)
    assert (call.outcome, call.answers) == ("not_interested", {})
    assert (await only_lead()).status == before and wa.alerts == []


async def test_ai_never_quotes_price(silent, ctx):  # noqa: F811
    lines = script_lines(SCRIPT, {"seller": "Asha", "product": "Soda"})
    said = [
        ("ai", lines[0]), ("buyer", "Yes"),
        ("ai", lines[1]), ("buyer", "What is the price?"),
        ("ai", NO_PRICE), ("buyer", "OK, 500 kg"),
        ("ai", lines[2]), ("buyer", "Surat"),
        ("ai", lines[3]), ("buyer", "This week"),
        ("ai", lines[4]), ("buyer", "What is your price?"),
        ("ai", lines[-1]),
    ]  # fmt: skip
    ctx["voice"].result = CallResult("answered", 80, tuple(said))
    await due_now(ctx, "voice_call")
    [call] = await rows(Call)
    assert call.outcome == "qualified"
    assert call.answers == {"quantity": "500 kg", "city": "Surat", "needed_by": "this_week"}


async def test_stub_provider_end_to_end(connected, wa, ctx):  # noqa: F811
    ctx["voice"] = MockVoice()
    assert (await connected.post("/calls/switch", json={"on": True})).status_code == 204
    await receive_lead(connected, ctx, SENDER_MOBILE="+91-9825011111")
    await due_now(ctx, "voice_call")
    [call] = await rows(Call)
    assert (call.provider, call.status, call.outcome) == ("mock", "completed", "qualified")
    assert (await only_lead()).status == "qualified" and len(wa.alerts) == 1
    [shown] = (await connected.get("/calls")).json()["calls"]
    assert shown["simulated"] is True
    types = [e.type for e in await rows(Event)]
    for expected in ("voice_access", "lead_received", "wa_sent", "followup_scheduled",
                     "call_placed", "call_ended", "call_answers", "seller_notified"):  # fmt: skip
        assert expected in types
