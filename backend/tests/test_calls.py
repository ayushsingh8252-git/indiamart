"""AI calls: the script, the two-minute limit, who may be called, and what comes out of a call."""

import asyncio
import json
import re
import selectors
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, func, select, update

from app import dev_call, seed, voice_access
from app.config import Settings, get_settings
from app.main import app
from app.models import (
    Call,
    CallConsent,
    DndSuppression,
    Event,
    Followup,
    Lead,
    Message,
    Seller,
    SellerSettings,
    UsageMonthly,
)
from app.services import guards
from app.services.call_answers import by_question, by_rules, fill_gaps, summary, wants_no_calls
from app.services.llm import Answer
from app.services.voice import (
    MAX_SECONDS,
    QUESTIONS,
    RING_SECONDS,
    SCRIPT,
    CallResult,
    MockVoice,
    VoiceError,
    VoiceProvider,
    make_voice,
    script_lines,
)
from app.services.whatsapp import WhatsAppError
from app.worker import (
    CALLS_AT_ONCE,
    alert_seller_of_call,
    call_lead,
    queue_due_followups,
    queue_missed_alerts,
    read_call,
)
from tests import test_whatsapp
from tests.conftest import SIGNUP
from tests.test_dashboard import act, only_lead
from tests.test_followups import names
from tests.test_intake import change, rows
from tests.test_quotes import quote_for_lead
from tests.test_whatsapp import (  # noqa: F401  fixtures
    BUYER,
    connected,
    ctx,
    receive_lead,
    reply,
    wa,
)

GOOD = ("Yes", "We need 500 kg", "Surat", "This week", "Around 25,000 rupees", "Regular supply")


def talk(*answers, names=None):
    """A transcript where the buyer gives these answers, in the order of the questions."""
    lines = script_lines(SCRIPT, names or {"seller": "Asha Chemicals", "product": "Soda"})
    turns = []
    for line, answer in zip(lines, answers, strict=False):
        turns += [("ai", line)] + ([("buyer", answer)] if answer else [])
    return tuple([*turns, ("ai", lines[-1])])


# --- Script


def test_the_script_follows_the_rules():
    lines = script_lines(SCRIPT, {"seller": "Asha Chemicals", "product": "Caustic Soda"})
    # At most 2.5 words a second, so the disclosure is over within 5 seconds
    assert "This call is handled by an AI assistant" in " ".join(lines[0].split()[:12])
    assert lines[-1].endswith("Our sales executive will call you shortly.")
    assert "Asha Chemicals" in lines[0] and "Caustic Soda" in lines[1]
    assert not re.search(r"₹|price|discount|rupee", " ".join(lines), re.I)
    # All lines plus six short answers fit into the two minutes
    assert len(" ".join(lines).split()) / 2.5 + 6 * 6 < MAX_SECONDS


@pytest.mark.parametrize("product", ["Soda ₹45/kg", "Soda best price", "Soda Rs. 45", None, " "])
def test_the_assistant_never_says_a_price(product):
    assert "about a product on" in script_lines(SCRIPT, {"seller": "A", "product": product})[1]


def test_names_are_not_placeholders():
    lines = script_lines(SCRIPT, {"seller": "{product}", "product": "{seller} \n x"})
    assert "{product}" in lines[0] and "{seller} x" in lines[1]


# --- Two minutes, on a clock that jumps


class JumpingLoop(asyncio.SelectorEventLoop):
    """Waiting takes no real time, but the clock shows it."""

    def __init__(self):
        super().__init__(selectors.SelectSelector())
        self.now = 0.0
        select_now = self._selector.select

        def jump(timeout=None):
            self.now += timeout or 0
            return select_now(0)

        self._selector.select = jump

    def time(self):
        return self.now


class SlowVoice(VoiceProvider):
    rupees_per_minute = Decimal("3.00")

    def __init__(self, ring=5, talk=1000, answer="answered", error=None, stuck=0):
        self.ring, self.talk, self.answer, self.error, self.stuck = ring, talk, answer, error, stuck
        self.hung_up, self.picked_up = [], None

    def clock(self):
        return asyncio.get_running_loop().time()

    async def start(self, to_phone, lines):
        if self.error == "start":
            raise VoiceError("no line")
        return "call-1"

    async def wait_for_answer(self, call):
        await asyncio.sleep(self.ring)
        if self.error == "ring":
            raise VoiceError("gone")
        self.picked_up = self.clock()
        return self.answer

    async def wait_for_end(self, call):
        await asyncio.sleep(self.talk)
        if self.error == "talk":
            raise VoiceError("gone")
        return self.talk

    async def hang_up(self, call):
        if self.stuck:
            self.stuck -= 1
            raise VoiceError("busy")
        self.hung_up.append(self.clock())

    async def get_transcript(self, call):
        if self.error == "transcript":
            raise VoiceError("gone")
        return [("ai", "Hello")]


def on_a_fast_clock(voice):
    with asyncio.Runner(loop_factory=JumpingLoop) as runner:
        return runner.run(voice.place_call(BUYER, SCRIPT, {}))


def test_hangs_up_at_exactly_120_seconds():
    assert MAX_SECONDS == 120
    voice = SlowVoice(talk=1000)
    result = on_a_fast_clock(voice)
    [hung_up] = voice.hung_up
    assert hung_up - voice.picked_up == pytest.approx(120, abs=0.01)
    assert (result.outcome, result.seconds) == ("answered", 120)


def test_a_short_call_ends_by_itself():
    voice = SlowVoice(talk=73.2)
    assert on_a_fast_clock(voice) == CallResult("answered", 74, (("ai", "Hello"),))
    assert voice.hung_up == []


def test_rings_for_45_seconds():
    voice = SlowVoice(ring=500)
    assert on_a_fast_clock(voice) == CallResult("no_answer")
    assert voice.hung_up == [pytest.approx(RING_SECONDS, abs=0.01)]


def test_when_the_provider_fails():
    assert on_a_fast_clock(SlowVoice(answer="busy")) == CallResult("busy")
    assert on_a_fast_clock(SlowVoice(error="start")) == CallResult("failed")
    voice = SlowVoice(error="ring")
    assert on_a_fast_clock(voice) == CallResult("failed") and len(voice.hung_up) == 1
    voice = SlowVoice(error="talk", talk=30)
    assert on_a_fast_clock(voice)[:2] == ("answered", 30) and len(voice.hung_up) == 1
    assert on_a_fast_clock(SlowVoice(error="transcript", talk=30)) == CallResult("answered", 30)
    voice = SlowVoice(stuck=2)
    on_a_fast_clock(voice)
    assert len(voice.hung_up) == 1  # tried again until it worked


def test_no_real_provider_can_be_switched_on(monkeypatch):
    monkeypatch.setenv("VOICE_BACKEND", "disabled")
    assert make_voice(Settings()) is None
    monkeypatch.setenv("VOICE_BACKEND", "sarvam")
    with pytest.raises(ValueError):
        Settings()


# --- What the buyer said


def test_good_answers():
    answers = by_rules(list(talk(*GOOD)))
    assert answers == {
        "quantity": "500 kg", "city": "Surat", "needed_by": "this_week",
        "budget": "Around 25,000 rupees", "order_type": "regular",
    }  # fmt: skip
    assert summary(answers) == (
        "500 kg, Surat, needed this week, regular orders, budget: Around 25,000 rupees"
    )


@pytest.mark.parametrize(
    ("question", "said", "found"),
    [
        ("quantity", "some material", None),
        ("quantity", "I don't know", None),
        ("quantity", "५०० किलो", "५०० किलो"),
        ("city", "Surat or Vadodara", None),
        ("city", "my factory", None),
        ("needed_by", "not this week", None),
        ("needed_by", "this week or this month", None),
        ("needed_by", "in 3 days", "this_week"),
        ("needed_by", "अगले महीने", "later"),
        ("needed_by", "Is hafte chahiye", "this_week"),
        ("budget", "no fixed budget", None),
        ("budget", "call me on 98765 43210", None),
        ("order_type", "one-time", "one_time"),
        ("order_type", "one time now, regular later", None),
        ("order_type", "Every month", "regular"),
    ],
)
def test_unclear_answers_are_left_out(question, said, found):
    turns = [("ai", QUESTIONS[question].format(product="Soda")), ("buyer", said)]
    assert by_rules(turns).get(question) == found


def test_hello_is_not_an_answer():
    assert by_question([("buyer", "Hello? Hello?"), ("ai", "Something else"), ("buyer", "?")]) == {}


def test_a_model_cannot_add_facts():
    turns = list(talk("Yes", "around five hundred", "Olpad near the highway", "soon", "", "hmm"))
    said = {
        "quantity": "five hundred", "city": "Olpad", "needed_by": "this_week",
        "budget": "", "order_type": "",
    }  # fmt: skip
    assert fill_gaps({}, said, turns) == {
        "quantity": "five hundred", "city": "Olpad", "needed_by": "this_week",
    }  # fmt: skip
    invented = {
        "quantity": "500 kg", "city": "Surat", "needed_by": "tomorrow",
        "budget": "25000", "order_type": ["regular"],
    }  # fmt: skip
    assert fill_gaps({}, invented, turns) == {}
    assert fill_gaps({}, {"city": "pad", "budget": 5, "order_type": "x" * 99}, turns) == {}
    unsure = list(talk("Yes", "", "", "I have no idea", "", "maybe"))
    assert fill_gaps({}, {"needed_by": "later", "order_type": "regular"}, unsure) == {}
    assert fill_gaps({"city": "Surat"}, {"city": "Olpad"}, turns) == {"city": "Surat"}


@pytest.mark.parametrize(
    ("said", "stop"),
    [
        ("Don't call me again", True), ("please do not call", True), ("Stop calling!", True),
        ("Remove my number", True), ("call mat karo", True), ("कॉल मत करो", True),
        ("Don’t call", True), ("Don't call me now, I am driving", False), ("Call me later", False),
        ("No thanks", False),
    ],
)  # fmt: skip
def test_asking_for_no_calls(said, stop):
    assert wants_no_calls([("buyer", said)]) is stop


def test_the_assistants_own_words_are_not_the_buyers():
    assert not wants_no_calls([("ai", "do not call")])


# --- The whole path


class FakeVoice(MockVoice):
    name = "fake"

    def __init__(self):
        self.result, self.calls, self.during = CallResult("answered", 74, talk(*GOOD)), [], None

    async def place_call(self, to_phone, script_id, metadata):
        self.calls.append((to_phone, script_id, metadata))
        if self.during:
            await self.during()
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


async def run_jobs(ctx):
    extra = {"call_lead": call_lead, "read_call": read_call}
    extra["alert_seller_of_call"] = alert_seller_of_call
    for job in await app.state.redis.queued_jobs():
        run = extra.get(job.function) or getattr(test_whatsapp, job.function)
        await run(ctx, *job.args)
    await app.state.redis.flushdb()


async def due_now(ctx, *kinds):
    async with app.state.sessionmaker() as db:
        await db.execute(update(Message).values(sent_at=Message.sent_at - timedelta(days=1)))
        await db.execute(
            update(Followup)
            .where(Followup.kind.in_(kinds), Followup.status == "scheduled")
            .values(due_at=func.now())
        )
        await db.commit()
    await queue_due_followups(ctx)
    await run_jobs(ctx)


@pytest.fixture
async def silent(connected, ctx):
    """A good lead that has not reacted to the first message."""
    ctx["voice"] = FakeVoice()
    await change(SellerSettings, voice_enabled=True)
    await receive_lead(connected, ctx)
    return connected


async def the_call() -> Followup | None:
    return next((f for f in await rows(Followup) if f.kind == "voice_call"), None)


async def outcome():
    call = await the_call()
    return call.status, call.cancelled_reason


async def voice_cost():
    return sum(u.cost_rupees for u in await rows(UsageMonthly) if u.kind == "voice")


async def test_silent_hot_lead_is_called(silent, wa, ctx):
    """The definition of done."""
    call = await the_call()
    assert timedelta(hours=3.9) < call.due_at - datetime.now(UTC) <= timedelta(hours=4)
    await queue_due_followups(ctx)
    await run_jobs(ctx)
    assert ctx["voice"].calls == []  # not before it is due
    await due_now(ctx, "voice_call")
    lead = await only_lead()
    [(phone, script, about)] = ctx["voice"].calls
    assert (phone, script, about["seller"]) == (BUYER, SCRIPT, "Asha Chemicals")

    page = (await silent.get(f"/leads/{lead.id}")).json()
    made = page["call"]
    assert (made["status"], made["outcome"], made["seconds"]) == ("completed", "qualified", 74)
    assert made["answers"]["city"] == "Surat" and "turns" not in made
    assert all(m["channel"] == "whatsapp" for m in page["messages"])
    [call] = await rows(Call)
    assert call.turns[0][1].startswith("Hello. This call is handled by an AI")
    assert ["buyer", "We need 500 kg"] in call.turns
    assert lead.score_reason.startswith("On the call: 500 kg, Surat, needed this week")
    assert lead.quantity_text and lead.status == "qualified"

    [(_, name, values)] = wa.alerts
    assert name == "leadlocker_seller_call_answered_v1"
    assert "500 kg, Surat" in values[2] and values[3] == BUYER
    assert await voice_cost() == pytest.approx(Decimal("3.50") * 74 / 60, abs=Decimal("0.001"))
    types = [e.type for e in await rows(Event)]
    assert types.count("call_placed") == types.count("call_ended") == 1
    # Nothing personal in the audit trail
    trail = json.dumps([e.payload for e in await rows(Event)])
    assert "Surat" not in trail and BUYER[3:] not in trail
    states = {f.kind: f.cancelled_reason for f in await rows(Followup)}
    assert states["chase_d1"] == states["chase_d3"] == states["chase_d7"] == "buyer_answered_call"


async def test_only_one_attempt(silent, ctx):
    ctx["voice"].result = CallResult("no_answer")
    await due_now(ctx, "voice_call")
    assert await outcome() == ("sent", None)
    call = await the_call()
    await asyncio.gather(*[call_lead(ctx, str(call.id)) for _ in range(3)])
    await due_now(ctx, "chase_d3", "voice_call")
    assert len(ctx["voice"].calls) == 1
    assert len([f for f in await rows(Followup) if f.kind == "voice_call"]) == 1
    assert (await only_lead()).status == "first_sent"  # the written reminders go on
    assert await voice_cost() == 0


async def test_workers_at_the_same_time_call_once(silent, ctx):
    await change(Followup, due_at=func.now())
    call = await the_call()
    await asyncio.gather(*[call_lead(ctx, str(call.id)) for _ in range(4)])
    assert len(ctx["voice"].calls) == 1


async def test_a_failed_call_is_not_repeated(silent, wa, ctx):
    ctx["voice"].result = RuntimeError("boom")
    await due_now(ctx, "voice_call")
    await due_now(ctx, "voice_call")
    assert await outcome() == ("failed", "call_failed")
    assert len(ctx["voice"].calls) == 1 and wa.alerts == [] and await voice_cost() == 0


async def test_a_reply_cancels_the_call(silent, ctx):
    await reply(silent, "ok")
    assert await outcome() == ("cancelled", "buyer_replied")
    await due_now(ctx, "voice_call")
    assert ctx["voice"].calls == []


async def test_reply_during_the_call(silent, ctx):
    ctx["voice"].during = lambda: reply(silent, "I am writing instead")
    await due_now(ctx, "voice_call")
    lead = await only_lead()
    assert lead.status == "replied" and lead.first_reply_at
    assert (await silent.get(f"/leads/{lead.id}")).json()["call"]


async def test_a_reply_after_the_call_is_still_reported(silent, wa, ctx):
    await due_now(ctx, "voice_call")
    await reply(silent, "Please call after 5")
    await run_jobs(ctx)
    assert [name for _, name, _ in wa.alerts] == [
        "leadlocker_seller_call_answered_v1",
        "leadlocker_seller_hot_reply_v1",
    ]


async def test_a_quote_cancels_the_call(silent, ctx):
    await quote_for_lead(silent)
    assert await outcome() == ("cancelled", "quote_sent")


@pytest.mark.parametrize(("action", "body"), [("won", None), ("lost", {"reason": "price"})])
async def test_closing_the_lead_cancels_the_call(silent, ctx, action, body):
    await act(silent, action, body or {})
    assert await outcome() == ("cancelled", "lead_closed")


async def no_consent():
    async with app.state.sessionmaker() as db:
        await db.execute(delete(CallConsent))
        await db.commit()


@pytest.mark.parametrize(
    ("setup", "reason"),
    [
        (lambda: change(Lead, first_reply_at=func.now()), "buyer_replied"),
        (lambda: change(Lead, status="won"), "lead_closed"),
        (lambda: change(Lead, status="spam"), "lead_spam"),
        (lambda: change(Lead, tier="cold"), "lead_cold"),
        (lambda: change(Lead, automation_paused=True), "lead_paused"),
        (lambda: change(Lead, buyer_phone="+14155550123"), "not_an_indian_mobile"),
        (lambda: change(Seller, plan="paused"), "seller_paused"),
        (lambda: change(SellerSettings, paused=True), "seller_paused"),
        (lambda: change(SellerSettings, voice_enabled=False), "voice_off"),
        (lambda: change(Seller, voice_budget_rupees=6), "voice_budget_hit"),
        (lambda: change(Followup, created_at=func.now() - timedelta(days=4)), "call_too_late"),
        (lambda: change(CallConsent, enquired_at=func.now() - timedelta(days=8)), "call_too_late"),
        (no_consent, "no_written_enquiry"),
    ],
)
async def test_who_is_not_called(silent, ctx, setup, reason):
    await setup()
    await due_now(ctx, "voice_call")
    assert await outcome() == ("cancelled", reason)
    assert ctx["voice"].calls == []
    skipped = [e.payload for e in await rows(Event) if e.type == "call_skipped"]
    assert skipped == [{"reason": reason}]


@pytest.mark.parametrize("mine", [True, False])
async def test_dnd_list_is_checked(silent, ctx, mine):
    async with app.state.sessionmaker() as db:
        seller_id = (await only_lead()).seller_id if mine else None
        db.add(DndSuppression(phone=BUYER, seller_id=seller_id, reason="dnd_registry"))
        await db.commit()
    await due_now(ctx, "voice_call")
    assert await outcome() == ("cancelled", "on_dnd_list")


async def test_no_calls_without_a_provider(silent, ctx):
    ctx["voice"] = None
    await due_now(ctx, "voice_call")
    assert await outcome() == ("cancelled", "voice_off")


@pytest.mark.parametrize("hour", [0, 9, 19, 23])
async def test_only_between_10_and_19(silent, ctx, noon, hour):
    noon["hour"] = hour
    await due_now(ctx, "voice_call")
    assert ctx["voice"].calls == []
    call = await the_call()
    assert call.status == "scheduled" and call.due_at > datetime.now(UTC)
    noon["hour"] = 10
    await due_now(ctx, "voice_call")
    assert len(ctx["voice"].calls) == 1


@pytest.mark.parametrize(
    ("hour", "minute", "wait"),
    [(9, 59, 1), (10, 0, None), (18, 57, None), (18, 58, 902), (19, 0, 900), (0, 0, 600)],
)
def test_calls_are_over_by_19(monkeypatch, hour, minute, wait):
    now = datetime(2027, 1, 5, hour, minute, tzinfo=guards.IST)
    monkeypatch.setattr(guards, "now_in_india", lambda: now)
    assert guards.until_call_hours() == (timedelta(minutes=wait) if wait else None)


async def test_budget_is_never_exceeded(silent, ctx):
    lead = await only_lead()
    async with app.state.sessionmaker() as db:
        month = guards.this_month()
        await guards.add_usage(db, lead.seller_id, "voice", month, 0, Decimal("293.01"))
        await db.commit()
    await due_now(ctx, "voice_call")
    assert await outcome() == ("cancelled", "voice_budget_hit")
    assert {"kind": "voice"} in [e.payload for e in await rows(Event) if e.type == "budget_hit"]


async def test_the_last_rupees_can_be_used(silent, ctx):
    lead = await only_lead()
    async with app.state.sessionmaker() as db:
        month = guards.this_month()
        await guards.add_usage(db, lead.seller_id, "voice", month, 0, Decimal("293.00"))
        await db.commit()
    ctx["voice"].result = CallResult("answered", 120, talk(*GOOD))
    await due_now(ctx, "voice_call")
    assert await voice_cost() == 300


async def past_calls(count, **values):
    """Calls to other leads of the same seller."""
    lead = await only_lead()
    async with app.state.sessionmaker() as db:
        ids = []
        for i in range(count):
            other = Lead(
                seller_id=lead.seller_id, im_lead_id=f"other-{i}",
                buyer_phone=f"+9198000{i:05}", score=50, tier="warm", status="first_sent",
            )  # fmt: skip
            db.add(other)
            await db.flush()
            call = {"status": "sent", "sent_at": func.now(), "due_at": func.now()} | values
            db.add(Followup(lead_id=other.id, seller_id=lead.seller_id, kind="voice_call", **call))
            ids.append(other.id)
        await db.commit()
    return ids


async def test_fifty_calls_a_day(silent, ctx):
    await past_calls(50)
    call = await the_call()
    await change(Followup, due_at=func.now())
    await call_lead(ctx, str(call.id))
    async with app.state.sessionmaker() as db:
        call = await db.get(Followup, call.id)
    assert call.status == "scheduled" and call.due_at > datetime.now(UTC)
    assert ctx["voice"].calls == []


async def test_yesterdays_calls_do_not_count(silent, ctx):
    await past_calls(50, sent_at=func.now() - timedelta(days=1, hours=1))
    await due_now(ctx, "voice_call")
    assert len(ctx["voice"].calls) == 1


async def test_same_buyer_is_not_called_for_another_lead(silent, ctx):
    [other] = await past_calls(1)
    async with app.state.sessionmaker() as db:
        await db.execute(update(Lead).where(Lead.id == other).values(buyer_phone=BUYER))
        await db.commit()
    async with app.state.sessionmaker() as db:
        mine = await db.scalar(
            select(Followup).where(Followup.status == "scheduled", Followup.kind == "voice_call")
        )
        mine.due_at = func.now()
        await db.commit()
        await db.refresh(mine)
    await call_lead(ctx, str(mine.id))
    async with app.state.sessionmaker() as db:
        assert (await db.get(Followup, mine.id)).cancelled_reason == "already_called"
    assert ctx["voice"].calls == []


async def test_calls_do_not_block_the_other_work(silent, ctx):
    await past_calls(CALLS_AT_ONCE + 3, status="scheduled", sent_at=None)
    await change(Followup, due_at=func.now())
    await queue_due_followups(ctx)
    jobs = [j.function for j in await app.state.redis.queued_jobs()]
    assert jobs.count("call_lead") == CALLS_AT_ONCE
    async with app.state.sessionmaker() as db:
        call = Followup.kind == "voice_call"
        await db.execute(update(Followup).where(call).values(status="sending", sent_at=func.now()))
        await db.commit()
    await app.state.redis.flushdb()
    await queue_due_followups(ctx)
    assert "call_lead" not in [j.function for j in await app.state.redis.queued_jobs()]


# --- When no call is planned


async def test_no_call_while_switched_off(connected, ctx):
    await receive_lead(connected, ctx)
    assert "first_reply" in {f.kind for f in await rows(Followup) if f.status == "sent"}
    assert await the_call() is None


async def test_no_call_for_a_poor_lead(connected, ctx):
    await change(SellerSettings, voice_enabled=True)
    await change(Seller, delivery_states=["Kerala"])
    await receive_lead(connected, ctx, QUERY_MESSAGE="Need 500 kg soda", SENDER_CITY="")
    assert (await only_lead()).tier == "cold"
    assert await the_call() is None


async def test_no_call_if_the_first_message_did_not_go_out(connected, wa, ctx):
    await change(SellerSettings, voice_enabled=True)
    wa.error = WhatsAppError(131000, retry=True)
    await receive_lead(connected, ctx)
    assert await the_call() is None


@pytest.mark.parametrize(
    ("hour", "wait"), [(6, 4), (9, 4), (14, 4), (15, 19), (20, 14), (23, 11), (0, 10)]
)
def test_planned_inside_calling_hours(noon, hour, wait):
    """Four hours later, or at the next 10:00."""
    noon["hour"] = hour
    assert round(guards.first_call_in() / timedelta(hours=1), 1) == wait


@pytest.mark.parametrize(
    ("changes", "recorded"),
    [
        ({}, True),
        ({"QUERY_TYPE": "B"}, True),
        ({"QUERY_TYPE": "P"}, False),
        ({"QUERY_TYPE": "BIZ"}, False),
        ({"QUERY_TIME": "yesterday"}, False),
        ({"QUERY_TIME": None}, False),
    ],
)
async def test_consent_comes_from_a_written_enquiry(connected, ctx, changes, recorded):
    await receive_lead(connected, ctx, **changes)
    found, lead = await rows(CallConsent), await only_lead()
    assert [c.enquiry_id for c in found] == ([lead.im_lead_id] if recorded else [])
    assert all(c.enquired_at <= lead.created_at for c in found)


async def test_follow_up_button_never_starts_a_call(silent, wa, ctx):
    async with app.state.sessionmaker() as db:
        await db.execute(
            update(Followup)
            .where(Followup.status == "scheduled", Followup.kind != "voice_call")
            .values(status="cancelled")
        )
        await db.commit()
    lead = await only_lead()
    assert (await silent.get(f"/leads/{lead.id}")).json()["can_send"] is False
    await act(silent, "send", {}, 409)
    assert names(wa.sent) == ["first_reply"]


# --- What comes out of a call


async def test_buyer_who_wants_no_calls(silent, wa, ctx):
    ctx["voice"].result = CallResult("answered", 12, talk("No. Do not call me again"))
    await due_now(ctx, "voice_call")
    [listed] = await rows(DndSuppression)
    lead = await only_lead()
    assert (listed.phone, listed.reason, listed.seller_id) == (BUYER, "call_stop", lead.seller_id)
    assert wa.alerts == [] and lead.status == "first_sent"
    assert [c.outcome for c in await rows(Call)] == ["no_calls"]
    assert not [f for f in await rows(Followup) if f.status == "scheduled"]


async def test_voicemail_changes_nothing(silent, wa, ctx):
    before = await only_lead()
    ctx["voice"].result = CallResult("answered", 20, talk("", "", ""))
    await due_now(ctx, "voice_call")
    after = await only_lead()
    assert (after.status, after.score_reason) == ("first_sent", before.score_reason)
    assert wa.alerts == []
    assert {f.status for f in await rows(Followup) if f.kind == "chase_d3"} == {"scheduled"}


async def test_answers_never_replace_what_the_buyer_wrote(silent, ctx):
    await change(Lead, quantity_text="2 tons", buyer_city="Pune", score_reason="2 tons, Pune")
    await due_now(ctx, "voice_call")
    lead = await only_lead()
    assert (lead.quantity_text, lead.buyer_city) == ("2 tons", "Pune")
    assert lead.score_reason.endswith("budget: Around 25,000 rupees. Enquiry: 2 tons, Pune")


async def test_missing_quantity_is_filled_in(silent, ctx):
    reason = "quantity not specified, outside your delivery states"
    await change(Lead, quantity_text=None, buyer_city=None, score_reason=reason)
    await due_now(ctx, "voice_call")
    lead = await only_lead()
    assert (lead.quantity_text, lead.buyer_city) == ("500 kg", "Surat")
    assert "not specified" not in lead.score_reason
    assert lead.score_reason.endswith("outside your delivery states")


class FakeLlm:
    providers = ["one"]

    def __init__(self, **data):
        self.data, self.prompts = data, []

    async def ask(self, prompt, schema):
        self.prompts.append(prompt)
        return [Answer(self.data, 100, Decimal("0.02"), "groq")]


async def test_a_model_fills_only_gaps(silent, ctx):
    ctx["llm"] = FakeLlm(quantity="900 kg", city="Olpad", needed_by="", budget="", order_type="")
    talked = talk("Yes", "500 kg", "Olpad, my number is 98765 43210", "This week")
    ctx["voice"].result = CallResult("answered", 60, talked)
    await due_now(ctx, "voice_call")
    page = (await silent.get(f"/leads/{(await only_lead()).id}")).json()
    assert page["call"]["answers"] == {
        "quantity": "500 kg", "city": "Olpad", "needed_by": "this_week",
    }  # fmt: skip
    assert "43210" not in ctx["llm"].prompts[0]
    assert {u.kind: u.cost_rupees for u in await rows(UsageMonthly)}["llm"] == Decimal("0.02")


async def test_a_model_is_not_asked_if_all_is_clear(silent, ctx):
    ctx["llm"] = FakeLlm()
    await due_now(ctx, "voice_call")
    assert ctx["llm"].prompts == []


async def test_a_model_can_make_an_answer_clear(silent, wa, ctx):
    ctx["llm"] = FakeLlm(quantity="five hundred", city="", needed_by="", budget="", order_type="")
    ctx["voice"].result = CallResult("answered", 30, talk("Yes", "around five hundred", "Hm"))
    await due_now(ctx, "voice_call")
    assert [c.outcome for c in await rows(Call)] == ["qualified"]
    assert (await only_lead()).status == "qualified" and len(wa.alerts) == 1


async def test_a_vague_talk_still_asks_the_seller_to_call(silent, wa, ctx):
    """The assistant has promised it."""
    ctx["voice"].result = CallResult("answered", 30, talk("Yes", "hmm", "my factory"))
    await due_now(ctx, "voice_call")
    assert [c.outcome for c in await rows(Call)] == ["unclear"]
    assert (await only_lead()).status == "first_sent" and len(wa.alerts) == 1


async def test_a_call_is_closed_if_the_worker_stops(silent, ctx):
    ctx["voice"].result = None  # nothing comes back
    await due_now(ctx, "voice_call")
    assert [c.status for c in await rows(Call)] == ["dialing"]
    await queue_due_followups(ctx)
    assert [c.status for c in await rows(Call)] == ["dialing"]
    await change(Call, started_at=func.now() - timedelta(minutes=11))
    await queue_due_followups(ctx)
    await queue_due_followups(ctx)
    assert [c.status for c in await rows(Call)] == ["failed"]
    assert [e.type for e in await rows(Event)].count("call_ended") == 1
    assert await voice_cost() == 7  # it may have happened, so the money stays counted


async def test_missed_alert_is_sent_later(silent, wa, ctx):
    wa.alert_error, ctx["email"].works = WhatsAppError(131000, retry=True), False
    await due_now(ctx, "voice_call")
    wa.alert_error = None
    await change(Event, created_at=func.now() - timedelta(minutes=1))
    for _ in range(2):
        await queue_missed_alerts(ctx)
        await run_jobs(ctx)
    assert [name for _, name, _ in wa.alerts] == ["leadlocker_seller_call_answered_v1"]


async def test_lead_deleted_during_the_call(silent, ctx):
    async def delete():
        async with app.state.sessionmaker() as db:
            await db.delete(await db.get(Lead, (await only_lead()).id))
            await db.commit()

    ctx["voice"].during = delete
    await due_now(ctx, "voice_call")
    assert await rows(Lead) == []


# --- Commands


async def test_voice_access(seller, capsys, monkeypatch):
    await voice_access.main("ASHA@example.com", True)
    assert (await rows(SellerSettings))[0].voice_enabled is True
    await voice_access.main("asha@example.com", False)
    assert (await rows(SellerSettings))[0].voice_enabled is False
    with pytest.raises(SystemExit):
        await voice_access.main("nobody@example.com", True)


# --- The Calls page


async def calls(client, show="all"):
    response = await client.get(f"/calls?show={show}")
    assert response.status_code == 200, response.text
    return response.json()


async def test_the_switch(connected, ctx):
    ctx["voice"] = FakeVoice()
    page = await calls(connected)
    assert (page["on"], page["available"], page["simulated"]) == (False, True, True)
    assert (await connected.post("/calls/switch", json={"on": True})).status_code == 204
    await receive_lead(connected, ctx)
    page = await calls(connected)
    assert (page["on"], page["planned"]) == (True, 1) and page["next_call"]
    assert (await connected.post("/calls/switch", json={"on": False})).status_code == 204
    page = await calls(connected)
    assert (page["on"], page["planned"], page["next_call"]) == (False, 0, None)
    assert await outcome() == ("cancelled", "voice_off")
    assert [e.payload["on"] for e in await rows(Event) if e.type == "voice_access"] == [True, False]


async def test_the_switch_without_a_provider(connected, monkeypatch):
    monkeypatch.setattr(get_settings(), "voice_backend", "disabled")
    response = await connected.post("/calls/switch", json={"on": True})
    assert (response.status_code, response.json()["detail"]) == (409, "calls_not_available")
    assert (await calls(connected))["available"] is False
    assert (await connected.post("/calls/switch", json={"on": False})).status_code == 204


async def test_list_and_detail(silent, ctx):
    await due_now(ctx, "voice_call")
    [call] = (await calls(silent))["calls"]
    assert (call["outcome"], call["simulated"]) == ("qualified", False)
    assert call["lead"]["buyer_phone"] == BUYER and "turns" not in call
    assert len((await calls(silent, "details"))["calls"]) == 1
    assert (
        (await calls(silent, "missed"))["total"] == (await calls(silent, "refused"))["total"] == 0
    )
    detail = (await silent.get(f"/calls/{call['id']}")).json()
    assert detail["turns"][1] == ["buyer", "Yes"] and detail["seconds"] == 74
    assert "cost_rupees" not in detail
    assert (await silent.get("/dashboard")).json()["calls"] == {"placed": 1, "qualified": 1}
    [task] = (await silent.get("/today")).json()["tasks"]
    assert task["kind"] == "call_back" and task["answers"]["city"] == "Surat"


async def test_calls_of_others_are_hidden(silent, ctx):
    await due_now(ctx, "voice_call")
    [call] = await rows(Call)
    other = SIGNUP | {"email": "other@example.com", "phone": "9825099999"}
    assert (await silent.post("/auth/signup", json=other)).status_code == 204
    assert (await calls(silent))["total"] == 0
    assert (await silent.get(f"/calls/{call.id}")).status_code == 404
    silent.cookies.clear()
    for path in ("/calls", f"/calls/{call.id}"):
        assert (await silent.get(path)).status_code == 401


async def test_demo_call(client, ctx, capsys):
    ctx["voice"] = MockVoice()
    await seed.main()
    async with app.state.sessionmaker() as db:
        phone = await db.scalar(
            select(Lead.buyer_phone)
            .join(Followup)
            .where(Followup.kind == "voice_call", Followup.status == "scheduled")
        )
    await dev_call.main(phone)
    await queue_due_followups(ctx)
    for job in await app.state.redis.queued_jobs():
        if job.function == "call_lead":
            await call_lead(ctx, *job.args)
    async with app.state.sessionmaker() as db:
        lead = await db.scalar(select(Lead).where(Lead.buyer_phone == phone))
    assert lead.status == "qualified" and "On a test call: 500 kg" in lead.score_reason
    with pytest.raises(SystemExit):
        await dev_call.main(phone)
