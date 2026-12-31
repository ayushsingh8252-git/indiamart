"""Calls through Sarvam, against a fake Sarvam. Nothing here reaches the real one."""

import json
import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func

from app import calls_lock, dev_call
from app.config import Settings, get_settings
from app.main import HideWebhookSecret, app
from app.models import Call, DndSuppression, Event, Lead, SellerSettings
from app.services.call_answers import by_question, by_rules
from app.services.call_lock import broken_rule, may_call, open_to_buyers
from app.services.sarvam import OPENING_HINDI, SarvamVoice
from app.services.voice import (
    CLOSING,
    NO_PRICE,
    QUESTIONS,
    SCRIPT,
    CallResult,
    Dialing,
    VoiceError,
    make_voice,
)
from app.worker import queue_due_followups, recover_lost_calls, tell_owner_calls_stopped
from tests.test_calls import (  # noqa: F401  fixtures
    GOOD,
    FakeVoice,
    due_now,
    outcome,
    silent,
    talk,
    the_call,
    voice_cost,
)
from tests.test_dashboard import only_lead
from tests.test_intake import change, rows
from tests.test_whatsapp import BUYER, connected, ctx, receive_lead, wa  # noqa: F401  fixtures

ON = {
    "voice_backend": "sarvam",
    "public_base_url": "https://app.example.com",
    "sarvam_api_key": "secret-key",
    "sarvam_org_id": "org",
    "sarvam_workspace_id": "work",
    "sarvam_agent_id": "agent",
    "sarvam_agent_version": 3,
    "sarvam_connection_id": "line",
    "sarvam_phone_number": "+918012345678",
}
YESTERDAY = datetime.now(UTC).date() - timedelta(days=1)


@pytest.fixture
def switched_on(monkeypatch):
    for name, value in ON.items():
        monkeypatch.setattr(get_settings(), name, value)
    monkeypatch.setattr(get_settings(), "voice_declared_on", YESTERDAY)
    return get_settings()


class FakeSarvam:
    def __init__(self):
        self.requests, self.answer = [], httpx.Response(200, json={"attempt_id": "try-1"})
        self.attempts, self.messages = [], []

    def __call__(self, request):
        self.requests.append(request)
        if request.method == "GET":
            if "/transcripts/" in request.url.path:
                return httpx.Response(200, json={"messages": self.messages})
            if self.answer.status_code >= 400:
                return self.answer
            return httpx.Response(200, json={"items": self.attempts})
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    @property
    def placed(self):
        return [json.loads(r.content) for r in self.requests if r.method == "POST"]


@pytest.fixture
def sarvam():
    return FakeSarvam()


@pytest.fixture
async def live(silent, ctx, switched_on, sarvam):  # noqa: F811
    """A silent lead, with calls going to the fake Sarvam."""
    ctx["voice"] = SarvamVoice(switched_on, httpx.MockTransport(sarvam))
    yield silent
    await ctx["voice"].close()


async def post_result(client, sarvam, attempt="try-1", status="connected", turns=None, **more):
    """What Sarvam sends after the call, to the address we gave it."""
    address = httpx.URL(sarvam.placed[0]["webhook_config"]["url"])
    body = {"attempt_id": attempt, "status": status, "duration": None} | more
    if status == "connected":
        words = talk(*GOOD) if turns is None else turns
        body["duration"] = more.get("duration", 74.2)
        body["interaction_transcript"] = [
            {"role": "agent" if who == "ai" else "user", "en_text": text} for who, text in words
        ]
    response = await client.post(address.path, json=body)
    assert response.status_code == 200, response.text


async def stops():
    return [e.payload["reason"] for e in await rows(Event) if e.type == "calls_stopped"]


# --- The lock


@pytest.fixture
def env(monkeypatch):
    for name, value in ON.items():
        monkeypatch.setenv(name.upper(), str(value))
    return monkeypatch


def test_what_sarvam_needs(env):
    assert isinstance(make_voice(Settings()), SarvamVoice)
    for name in ("SARVAM_API_KEY", "SARVAM_CONNECTION_ID", "SARVAM_PHONE_NUMBER"):
        with env.context() as m, pytest.raises(ValueError, match=name):
            m.setenv(name, "")
            Settings()
    env.setenv("PUBLIC_BASE_URL", "http://app.example.com")
    with pytest.raises(ValueError, match="https"):
        Settings()


def test_buyers_only_after_the_declaration(env):
    env.setenv("VOICE_TEST_NUMBERS", "+919812345678, +919812345679")
    env.setenv("VOICE_DECLARED_ON", "")  # as in an unfinished .env
    settings = Settings()
    assert not open_to_buyers(settings) and not may_call(settings, BUYER)
    assert may_call(settings, "+919812345679") and not may_call(settings, None)
    env.setenv("WHATSAPP_BACKEND", "disabled")
    env.setenv("VOICE_DECLARED_ON", YESTERDAY.isoformat())
    settings = Settings()
    assert open_to_buyers(settings) and may_call(settings, BUYER)
    assert not may_call(settings, "+915550100114")  # sample leads


def test_a_declaration_must_be_real(env):
    env.setenv("WHATSAPP_BACKEND", "disabled")
    for value in ("yes", (YESTERDAY + timedelta(days=9)).isoformat()):
        env.setenv("VOICE_DECLARED_ON", value)
        with pytest.raises(ValueError):
            Settings()
    env.setenv("VOICE_DECLARED_ON", YESTERDAY.isoformat())
    env.setenv("WHATSAPP_BACKEND", "mock")
    with pytest.raises(ValueError, match="WHATSAPP_BACKEND=mock"):
        Settings()
    env.setenv("VOICE_DECLARED_ON", "")
    env.setenv("VOICE_TEST_NUMBERS", "98123 45678")
    with pytest.raises(ValueError):
        Settings()


async def test_locked_until_declared(live, ctx, sarvam, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "voice_declared_on", None)
    page = (await live.get("/calls")).json()
    assert (page["available"], page["simulated"]) == (False, False)
    response = await live.post("/calls/switch", json={"on": True})
    assert (response.status_code, response.json()["detail"]) == (409, "calls_not_available")
    with pytest.raises(SystemExit):
        await dev_call.main(BUYER)
    await due_now(ctx, "voice_call")
    assert sarvam.requests == [] and await rows(Call) == []


async def test_no_call_is_planned_while_locked(connected, ctx, switched_on, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "voice_declared_on", None)
    await change(SellerSettings, voice_enabled=True)
    await receive_lead(connected, ctx)
    assert await the_call() is None


async def test_the_owners_phone_can_be_called(live, ctx, sarvam, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "voice_declared_on", None)
    monkeypatch.setattr(get_settings(), "voice_test_numbers", BUYER)
    await dev_call.main(BUYER)
    await due_now(ctx, "voice_call")
    assert [p["user_config"]["user_phone_number"] for p in sarvam.placed] == [BUYER]


# --- Dialing


async def test_what_is_sent(live, ctx, sarvam):  # noqa: F811
    await change(Lead, buyer_state="Karnataka")
    await due_now(ctx, "voice_call")
    [request] = sarvam.requests
    assert str(request.url) == (
        "https://apps.sarvam.ai/api/outbounds/v1/orgs/org/workspaces/work/outbounds"
    )
    assert request.headers["x-api-key"] == "secret-key"
    [sent] = sarvam.placed
    config, lead = sent["app_config"], await only_lead()
    assert (config["app_id"], config["app_version"]) == ("agent", 3)
    assert config["connection_config"] == {
        "connection_id": "line",
        "agent_phone_number": "+918012345678",
    }
    assert config["agent_variables"] == {
        "seller_name": "Asha Chemicals",
        "product": lead.product_asked,
    }
    opening = config["app_overrides"]
    assert opening["initial_language_name"] == "English"
    assert (
        "handled by an AI assistant, on behalf of Asha Chemicals" in opening["initial_bot_message"]
    )
    assert sent["webhook_config"]["url"].startswith("https://app.example.com/webhooks/voice/")
    [call] = await rows(Call)
    assert (call.status, call.provider, call.provider_call_id) == ("dialing", "sarvam", "try-1")
    assert not call.simulated
    assert await voice_cost() == Decimal("7.80")  # set aside until the result comes


@pytest.mark.parametrize("state", ["Uttar Pradesh", " gujarat "])
async def test_hindi_opening(switched_on, sarvam, state):
    voice = SarvamVoice(switched_on, httpx.MockTransport(sarvam))
    about = {"seller": "Asha", "product": "Soda ₹45", "state": state, "report_url": "https://x"}
    assert await voice.place_call(BUYER, SCRIPT, about) == Dialing("try-1")
    config = sarvam.placed[0]["app_config"]
    assert config["app_overrides"] == {
        "initial_bot_message": OPENING_HINDI.replace("{seller}", "Asha"),
        "initial_language_name": "Hindi",
    }
    assert config["agent_variables"]["product"] == "a product"  # never a price
    await voice.close()


@pytest.mark.parametrize(
    ("answer", "status", "cost", "stopped"),
    [
        (httpx.ConnectError("x"), "failed", 0, []),
        (httpx.Response(429), "failed", 0, []),
        # The phone may be ringing: wait for the result, and keep the money counted
        (httpx.ReadTimeout("x"), "dialing", Decimal("7.80"), []),
        (httpx.Response(502), "dialing", Decimal("7.80"), []),
        (httpx.Response(200, text="?"), "dialing", Decimal("7.80"), []),
        # Every other lead would lose its only call in the same way
        (httpx.Response(401), "failed", 0, ["refused"]),
        (httpx.Response(422, json={"detail": BUYER}), "failed", 0, ["refused"]),
    ],
)
async def test_when_sarvam_does_not_accept(
    live, ctx, sarvam, caplog, answer, status, cost, stopped
):  # noqa: F811
    sarvam.answer = answer
    await due_now(ctx, "voice_call")
    await due_now(ctx, "voice_call")
    assert len(sarvam.placed) == 1  # never a second attempt
    assert [c.status for c in await rows(Call)] == [status]
    assert await voice_cost() == cost and await stops() == stopped
    assert BUYER not in caplog.text and "secret-key" not in caplog.text


@pytest.mark.parametrize(
    ("seconds", "rupees"), [(0, 0), (1, "3.70"), (30, "3.70"), (31, "3.90"), (61, "7.60"),
                            (120, "7.80"), (121, "11.50")]
)  # fmt: skip
def test_price(switched_on, seconds, rupees):
    assert SarvamVoice(switched_on).cost(seconds) == Decimal(rupees)


# --- The result


async def test_the_whole_path(live, wa, ctx, sarvam):  # noqa: F811
    """The definition of done, with the assistant's own words and Sarvam's own findings."""
    await due_now(ctx, "voice_call")
    turns = [
        ("ai", "Hello. This call is being made by an AI assistant for Asha Chemicals."),
        ("buyer", "Yes, tell me"),
        ("ai", "Thank you. How much caustic soda do you require?"),
        ("buyer", "500 kg. What is the price?"),
        ("ai", NO_PRICE + " Where should we deliver it?"),
        ("buyer", "Olpad side"),
        ("ai", "Okay, Olpad. By when do you need it?"),
        ("buyer", "This week"),
        ("ai", "Thank you. Our sales executive will call you shortly."),
    ]
    found = {"quantity": "500 kg", "city": "Olpad", "budget": "₹90,000", "seller_name": "Asha"}
    await post_result(live, sarvam, turns=turns, final_agent_variables=found)
    await due_now(ctx)
    [call] = await rows(Call)
    assert (call.status, call.outcome, call.seconds) == ("completed", "qualified", 75)
    # The budget was never mentioned, so it is not believed
    assert call.answers == {"quantity": "500 kg", "city": "Olpad", "needed_by": "this_week"}
    assert (await only_lead()).score_reason.startswith("On the call: 500 kg, Olpad")
    assert len(wa.alerts) == 1 and await stops() == []
    assert await voice_cost() == Decimal("7.60")
    # The same result again changes nothing
    await post_result(live, sarvam, turns=turns, duration=500)
    assert await voice_cost() == Decimal("7.60") and await stops() == []
    trail = json.dumps([e.payload for e in await rows(Event)])
    assert "Olpad" not in trail and BUYER[3:] not in trail


async def test_national_do_not_disturb(live, ctx, sarvam):  # noqa: F811
    await due_now(ctx, "voice_call")
    reason = "exotel: Phone number is registered under TRAI NDNC"
    await post_result(live, sarvam, status="failed", failure_reason=reason)
    [entry] = await rows(DndSuppression)
    assert (entry.phone, entry.seller_id, entry.reason) == (BUYER, None, "dnd_registry")
    assert await voice_cost() == 0 and await stops() == []


# --- The emergency stop


NOTICE = ("ai", "Hello, I am an AI assistant.")


@pytest.mark.parametrize(
    ("seconds", "turns", "rule"),
    [
        (121, (NOTICE,), None),  # 120.4 seconds, rounded up
        (122, (NOTICE,), "too_long"),
        (60, (("buyer", "Hello?"), ("ai", "Hello."), NOTICE), None),
        (60, (("ai", "Hello, I am Asha."), ("buyer", "Hi"), NOTICE), "no_ai_notice"),
        (60, (("ai", "We said hello"),), "no_ai_notice"),
        (60, (NOTICE, ("ai", "It is ₹45 per kg")), "named_a_price"),
        (60, (NOTICE, ("ai", "It costs 1,200 rupees")), "named_a_price"),
        (60, (NOTICE, ("ai", "500 kg this week, right?")), None),
        (60, (NOTICE, ("ai", NO_PRICE), ("ai", CLOSING)), None),
        (60, (NOTICE, ("buyer", "25,000 rupees"), ("ai", "Rs. 25000, noted")), None),
        (60, (NOTICE, ("buyer", "twenty five thousand"), ("ai", "Rs 25,000, noted")), None),
        (60, (NOTICE, ("buyer", "two hundred kg"), ("ai", "That is ₹45 a kg")), "named_a_price"),
        (0, (), None),
    ],
)
def test_broken_rules(seconds, turns, rule):
    assert broken_rule(CallResult("answered", seconds, turns)) == rule


async def test_a_long_call_stops_all_calls(live, ctx, sarvam, monkeypatch):  # noqa: F811
    await due_now(ctx, "voice_call")
    await post_result(live, sarvam, duration=140)
    assert "tell_owner_calls_stopped" in [
        job.function for job in await app.state.redis.queued_jobs()
    ]
    [call] = await rows(Call)
    assert (call.seconds, call.cost_rupees) == (140, Decimal("11.50"))
    assert await stops() == ["too_long"]
    assert (await live.get("/calls")).json()["available"] is False

    # The owner is told, once
    monkeypatch.setattr(get_settings(), "owner_email", "owner@example.com")
    await tell_owner_calls_stopped(ctx)
    [(to, _, text)] = ctx["email"]
    assert to == "owner@example.com" and "longer than two minutes" in text


async def test_nobody_is_called_while_stopped(live, ctx, sarvam, capsys, monkeypatch):  # noqa: F811
    fake = httpx.MockTransport(sarvam)
    monkeypatch.setattr(calls_lock, "SarvamVoice", lambda s: SarvamVoice(s, fake))
    await calls_lock.main("stop")
    assert "STOPPED. You stopped" in capsys.readouterr().out
    await due_now(ctx, "voice_call")
    assert sarvam.placed == [] and await outcome() == ("scheduled", None)
    assert (await the_call()).due_at > datetime.now(UTC) + timedelta(minutes=55)
    await calls_lock.main("resume")
    said = capsys.readouterr().out
    assert "Calls can go out to buyers" in said and "the IDs work" in said
    await due_now(ctx, "voice_call")
    assert len(sarvam.placed) == 1
    sarvam.answer = httpx.Response(401)
    await calls_lock.main("status")
    assert "something is wrong with the key" in capsys.readouterr().out


async def test_a_second_call_by_sarvam_stops_all_calls(live, ctx, sarvam):  # noqa: F811
    await due_now(ctx, "voice_call")
    await post_result(live, sarvam, status="no_answer")
    await post_result(live, sarvam, status="no_answer")
    assert await stops() == []
    await post_result(live, sarvam, attempt="try-2")
    assert await stops() == ["called_twice"]
    assert [c.status for c in await rows(Call)] == ["no_answer"]


# --- Results that got lost


async def test_a_lost_result_is_looked_up(live, ctx, sarvam):  # noqa: F811
    await due_now(ctx, "voice_call")
    await recover_lost_calls(ctx)
    assert len(sarvam.requests) == 1  # it may still be going on
    await change(Call, started_at=func.now() - timedelta(minutes=5))
    attempt = {"attempt_id": "try-1", "interaction_id": "20261231/abc", "end_datetime": None}
    attempt |= {"connectivity_status": "connected", "duration_in_seconds": 74.2}
    sarvam.attempts = [{"attempt_id": "other"}, attempt]
    await recover_lost_calls(ctx)
    assert [c.status for c in await rows(Call)] == ["dialing"]
    attempt["end_datetime"] = "2026-12-31T10:00:00"
    sarvam.messages = [
        {"role": "assistant" if who == "ai" else "user", "content": text}
        for who, text in talk(*GOOD)
    ]
    await recover_lost_calls(ctx)
    [call] = await rows(Call)
    assert (call.status, call.outcome, call.seconds) == ("completed", "qualified", 75)
    assert sarvam.requests[-1].url.path.endswith("/org/work/agent/transcripts/20261231/abc")
    assert "On the call: 500 kg" in (await only_lead()).score_reason


async def test_a_failed_look_up_is_harmless(live, ctx, sarvam):  # noqa: F811
    await due_now(ctx, "voice_call")
    await change(Call, started_at=func.now() - timedelta(minutes=5))
    sarvam.answer = httpx.Response(500)
    await recover_lost_calls(ctx)
    with pytest.raises(VoiceError, match="500"):
        await ctx["voice"].check()
    assert [c.status for c in await rows(Call)] == ["dialing"]


async def test_a_very_late_result_still_counts(live, ctx, sarvam):  # noqa: F811
    await due_now(ctx, "voice_call")
    await change(Call, started_at=func.now() - timedelta(minutes=11))
    await queue_due_followups(ctx)
    assert [c.status for c in await rows(Call)] == ["failed"]
    await post_result(live, sarvam, duration=900)
    [call] = await rows(Call)
    assert (call.status, call.outcome, call.seconds) == ("capped", "qualified", 900)
    assert await stops() == ["too_long"]
    assert await voice_cost() == call.cost_rupees == Decimal("58.50")


# --- Understanding the assistant's own words


@pytest.mark.parametrize(
    ("line", "question"),
    [
        *[
            (line.format(product="Soda") if "{" in line else line, q)
            for q, line in QUESTIONS.items()
        ],
        ("How many bags would you like?", "quantity"),
        ("आपको कितनी मात्रा चाहिए?", "quantity"),
        ("Noted, 500 kg. Which location should we deliver to?", "city"),
        ("माल किस शहर में भेजना है?", "city"),
        ("How soon do you need the material?", "needed_by"),
        ("आपको यह कब तक चाहिए?", "needed_by"),
        ("क्या आपका कोई बजट है?", "budget"),
        ("Do you need it one time or on a regular basis?", "order_type"),
    ],
)
def test_questions_are_recognised(line, question):
    assert by_question([("ai", line), ("buyer", "x")]) == {question: "x"}


def test_nothing_is_noted_after_the_goodbye():
    turns = [("ai", QUESTIONS["city"]), ("buyer", "Surat"), ("ai", CLOSING), ("buyer", "Pune")]
    assert by_rules(turns) == {"city": "Surat"}


# --- Around it


def test_the_secret_in_the_address_is_not_logged():
    path = "/webhooks/voice/123/abcdef"
    record = logging.LogRecord("x", 20, "", 0, "%s", (path,), None)
    HideWebhookSecret().filter(record)
    assert record.getMessage() == "/webhooks/voice/123/***"


def test_the_guide_has_the_right_words():
    """What the owner pastes into Sarvam must be the script that was approved."""
    guide = Path(__file__).parents[1] / "app" / "prompts" / "sarvam_agent.txt"
    text = guide.read_text("utf-8")
    for line in (*QUESTIONS.values(), CLOSING, NO_PRICE):
        assert line.replace("{product}", "{{product}}") in text
    assert "{seller_name}" not in text.replace("{{seller_name}}", "")
